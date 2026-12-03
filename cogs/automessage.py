import asyncio
from collections import deque
from datetime import timedelta

import discord
from discord.ext import commands

import config


AUDIT_RETRY_DELAYS = (1.0, 2.0, 3.0)
AUDIT_AFTER_LOOKBACK_SECONDS = 30
AUDIT_LOG_LIMIT = 20
PROCESSED_ENTRY_LIMIT = 1_000


def build_verify_welcome_message(member_id: int) -> str:
    return (
        f"Welcome <@{member_id}> đến với server!!!\n"
        "1. Hãy đọc kĩ lại luật ở <#1536090130077454426> để tránh những vi phạm không đáng có nhé\n"
        "2. Bạn có thể pick role ở <#1536304999406116907>\n"
        "3. Map của server bạn có thể check ở <#1547643188406124624>\n"
        "Chúc bạn có những thời gian vui vẻ ở server\n"
        "(ﾉ◕ヮ◕)ﾉ*:･ﾟ✧ 💓 Doki doki~ ☁️ Fuwa fuwa~ ✨ Kira kira~ 🍰 Oishiku nare~ 🫶 Moe moe kyun~! 💖✨🎀"
    )


def role_was_added(before: discord.Member, after: discord.Member, role_id: int) -> bool:
    before_role_ids = {role.id for role in getattr(before, "roles", ())}
    after_role_ids = {role.id for role in getattr(after, "roles", ())}
    return role_id not in before_role_ids and role_id in after_role_ids


def _resolve_entry_actor_id(entry: discord.AuditLogEntry) -> int | None:
    actor_id = getattr(entry, "user_id", None)
    if actor_id is not None:
        return actor_id
    return getattr(getattr(entry, "user", None), "id", None)


def _resolve_entry_target_id(entry: discord.AuditLogEntry) -> int | None:
    target_id = getattr(getattr(entry, "target", None), "id", None)
    if target_id is not None:
        return target_id
    return getattr(entry, "_target_id", None)


def audit_entry_matches(
    entry: discord.AuditLogEntry,
    actor_id: int,
    target_id: int | None,
    role_id: int,
) -> bool:
    if getattr(entry, "action", None) is not discord.AuditLogAction.member_role_update:
        return False
    if actor_id > 0 and _resolve_entry_actor_id(entry) != actor_id:
        return False
    entry_target_id = _resolve_entry_target_id(entry)
    if entry_target_id is None:
        return False
    if target_id is not None and entry_target_id != target_id:
        return False
    added_roles = getattr(getattr(entry, "after", None), "roles", ())
    return any(getattr(role, "id", None) == role_id for role in added_roles)


class AutoMessageCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._processed_entry_ids: set[int] = set()
        self._processed_entry_order: deque[int] = deque()
        self._dedupe_lock = asyncio.Lock()

    def _remember_entry(self, entry_id: int) -> None:
        if len(self._processed_entry_order) >= PROCESSED_ENTRY_LIMIT:
            expired_entry_id = self._processed_entry_order.popleft()
            self._processed_entry_ids.discard(expired_entry_id)
        self._processed_entry_order.append(entry_id)
        self._processed_entry_ids.add(entry_id)

    def _forget_entry(self, entry_id: int) -> None:
        self._processed_entry_ids.discard(entry_id)
        try:
            self._processed_entry_order.remove(entry_id)
        except ValueError:
            pass

    async def _claim_entry(self, entry_id: int) -> bool:
        async with self._dedupe_lock:
            if entry_id in self._processed_entry_ids:
                return False
            self._remember_entry(entry_id)
            return True

    async def _find_matching_entry(
        self,
        guild: discord.Guild,
        target_id: int,
        audit_after,
    ):
        actor_id = config.AUTO_MESSAGE_ACTOR_BOT_ID
        role_id = config.AUTO_MESSAGE_ROLE_ID
        query_kwargs = {
            "limit": AUDIT_LOG_LIMIT,
            "action": discord.AuditLogAction.member_role_update,
            "after": audit_after,
        }
        if actor_id > 0:
            query_kwargs["user"] = discord.Object(id=actor_id)
        async for entry in guild.audit_logs(**query_kwargs):
            if audit_entry_matches(entry, actor_id, target_id, role_id):
                return entry
        return None

    async def _wait_for_matching_entry(
        self,
        guild: discord.Guild,
        target_id: int,
        audit_after,
    ):
        for delay in AUDIT_RETRY_DELAYS:
            await asyncio.sleep(delay)
            try:
                entry = await self._find_matching_entry(guild, target_id, audit_after)
            except (discord.Forbidden, discord.HTTPException) as error:
                print(f"[AutoMessageCog] Không đọc được audit log: {error}")
                continue
            if entry is not None:
                return entry
        return None

    async def _resolve_target_channel(self, guild: discord.Guild):
        channel_id = config.AUTO_MESSAGE_CHANNEL_ID
        if not channel_id:
            print("[AutoMessageCog] Chưa cấu hình AUTO_MESSAGE_CHANNEL_ID.")
            return None
        channel = guild.get_channel_or_thread(channel_id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"[AutoMessageCog] Không tìm thấy channel thông báo {channel_id}: {error}"
                )
                return None
        if not hasattr(channel, "send"):
            print(f"[AutoMessageCog] Channel {channel_id} không hỗ trợ gửi tin nhắn.")
            return None
        return channel

    async def _send_verify_message(
        self,
        guild: discord.Guild,
        entry_id: int,
        target_id: int,
    ) -> None:
        if not await self._claim_entry(entry_id):
            return

        channel = await self._resolve_target_channel(guild)
        if channel is None:
            self._forget_entry(entry_id)
            return

        message = build_verify_welcome_message(target_id)
        allowed_mentions = discord.AllowedMentions(
            everyone=False,
            roles=False,
            users=[discord.Object(id=target_id)],
            replied_user=False,
        )
        try:
            await channel.send(message, allowed_mentions=allowed_mentions)
            print(
                f"[AutoMessageCog] Đã gửi thông báo verify cho {target_id} vào channel {channel.id}."
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            self._forget_entry(entry_id)
            print(f"[AutoMessageCog] Không gửi được thông báo verify: {error}")

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        guild = getattr(entry, "guild", None)
        guild_id = getattr(config.MAIN_GUILD_ID, "id", config.MAIN_GUILD_ID)
        if getattr(guild, "id", None) != guild_id:
            return

        role_id = config.AUTO_MESSAGE_ROLE_ID
        if not role_id:
            return

        actor_id = config.AUTO_MESSAGE_ACTOR_BOT_ID
        if not audit_entry_matches(entry, actor_id, None, role_id):
            return

        target_id = _resolve_entry_target_id(entry)
        if target_id is None:
            return

        await self._send_verify_message(guild, entry.id, target_id)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild_id = getattr(config.MAIN_GUILD_ID, "id", config.MAIN_GUILD_ID)
        if getattr(after.guild, "id", None) != guild_id:
            return

        role_id = config.AUTO_MESSAGE_ROLE_ID
        if not role_id or not role_was_added(before, after, role_id):
            return

        audit_after = discord.utils.utcnow() - timedelta(seconds=AUDIT_AFTER_LOOKBACK_SECONDS)
        entry = await self._wait_for_matching_entry(after.guild, after.id, audit_after)
        if entry is None:
            print(
                f"[AutoMessageCog] Member {after.id} nhận role {role_id} "
                f"nhưng không tìm thấy audit log khớp (actor_id={config.AUTO_MESSAGE_ACTOR_BOT_ID})."
            )
            return

        await self._send_verify_message(after.guild, entry.id, after.id)


async def setup(bot: commands.Bot):
    await bot.add_cog(AutoMessageCog(bot))

import discord
from discord.ext import commands
from discord import app_commands
import asyncio
import os
import time

import config
from cogs.common import (
    allowed_role_ids,
    allowed_user_ids,
    apply_role_update,
    begin_moderation_command,
    convert_time,
    duration_exceeds_discord_timestamp,
    effective_top_role,
    format_discord_end_time,
    format_duration_display,
    has_allowed_role,
    is_guild_owner,
    load_json_dict,
    parse_monkeys,
    role_ids_to_roles,
    roles_to_remove_ids,
    save_json_dict,
    shares_allowed_role,
)
from cogs.nhapkho import NhapKhoCommandResultView

DATA_FILE = os.path.join(config.DATA_DIR, "radao_data.json")
RADAO_EXPIRE_ACTION_BAN = "ban"
AUTOBAN_EXPIRED_BAN_REASON = "Autoban: không được gỡ radao sau 1 tuần"
PUNISHMENT_RADAO = "radao"
PUNISHMENT_NHAPKHO = "nhapkho"
DEFAULT_PUNISH_REASONS = {
    PUNISHMENT_RADAO: "Thằng ban thích thì cho ra đảo thôi",
    PUNISHMENT_NHAPKHO: "Thằng ban thích thì cho nhập kho thôi",
}


def resolve_punishment_reason(punishment: str, reason: str | None) -> str:
    return reason or DEFAULT_PUNISH_REASONS[punishment]


def moderation_target_rejection(
    interaction: discord.Interaction,
    member: discord.Member,
) -> str | None:
    if is_guild_owner(interaction):
        return None
    if member.id == interaction.user.id:
        if interaction.user.id != config.SELF_BAN_ALLOWED_ID:
            return "Đừng tự bắn vào chân thế chứ bro"
        return None

    target_top_role = effective_top_role(member)
    if target_top_role > interaction.user.top_role:
        return f"Bạn không thể timeout {member.mention} — người này có quyền cao hơn bạn."
    if (
        target_top_role == interaction.user.top_role
        and not shares_allowed_role(interaction.user, member)
    ):
        return f"Không thể timeout {member.mention} — người này có cùng role với bạn."
    return None


class RadaoNoticeView(discord.ui.LayoutView):
    PANEL_TITLE = "# ĐẢO KHỈ | MONKEY ISLAND\n"

    def __init__(
        self,
        member: discord.Member,
        reason: str,
        *,
        end_timestamp: int | None = None,
        notice_reason: str | None = None,
        expire_action: str | None = None,
        time_text: str | None = None,
    ):
        super().__init__(timeout=None)

        if time_text is None:
            permanent = end_timestamp is None
            if permanent:
                time_text = format_discord_end_time(end_timestamp, include_full=True)
            else:
                end_time_text = format_discord_end_time(end_timestamp, include_full=True)
                if end_time_text == "infinity":
                    time_text = end_time_text
                elif expire_action == RADAO_EXPIRE_ACTION_BAN:
                    time_text = f"Ban sau {end_time_text}."
                else:
                    time_text = f"Thả sau {end_time_text}."
        self.time_text = time_text
        display_reason = notice_reason or reason

        panel_text = (
            "### 👤 ĐỐI TƯỢNG\n"
            f"> {member.mention}\n"
            "### ⏳ ĐẾM NGƯỢC\n"
            f"> **{time_text}**\n"
            "### 📝 LÝ DO\n"
            f"> **{display_reason}**\n"
        )

        items = [
            discord.ui.TextDisplay(self.PANEL_TITLE),
            discord.ui.Separator(),
            discord.ui.TextDisplay(panel_text),
        ]

        items.extend([
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# Update <t:{int(time.time())}:f>"),
        ])

        container = discord.ui.Container(*items)
        self.add_item(container)


class RadaoCommandResultView(discord.ui.LayoutView):
    def __init__(
        self,
        result_lines: list[str],
        *,
        duration_text: str,
        reason: str,
        reason_lines: list[str] | None = None,
    ):
        super().__init__(timeout=None)

        result_text = "\n".join(f"> {line}" for line in result_lines)
        if not result_text:
            result_text = "> Không có đối tượng nào được xử lý."
        reason_entries = [reason, *(reason_lines or [])]
        reason_text = "\n".join(f"> **{line}**" for line in reason_entries)
        panel_text = (
            "### 👤 ĐỐI TƯỢNG\n"
            f"{result_text}\n"
            "### ⏳ THỜI GIAN\n"
            f"> **{duration_text}**\n"
            "### 📝 LÝ DO\n"
            f"{reason_text}\n"
        )
        items = [
            discord.ui.TextDisplay(panel_text),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# Update <t:{int(time.time())}:f>"),
        ]

        container = discord.ui.Container(*items)
        self.add_item(container)


class BanCommandResultView(discord.ui.LayoutView):
    def __init__(
        self,
        user: discord.Member,
        *,
        status: str = "Đã ban khỏi server.",
        reason: str | None = None,
    ):
        super().__init__(timeout=None)

        reason_text = ""
        if reason:
            reason_text = (
                "### 📝 LÝ DO\n"
                f"> **{reason}**\n"
            )
        panel_text = (
            "### 👤 ĐỐI TƯỢNG\n"
            f"> {user.mention}\n"
            "### ‼️ TRẠNG THÁI\n"
            f"> **{status}**\n"
            f"{reason_text}"
        )
        items = [
            discord.ui.TextDisplay(panel_text),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# Update <t:{int(time.time())}:f>"),
        ]

        container = discord.ui.Container(*items)
        self.add_item(container)


class GiaicuuCommandResultView(discord.ui.LayoutView):
    def __init__(self, result_lines: list[str]):
        super().__init__(timeout=None)

        result_text = "\n".join(f"> {line}" for line in result_lines)
        panel_text = (
            "### 🚁 ĐỘI CỨU HỘ DADEN 🏥\n"
            f"{result_text}\n"
        )
        items = [
            discord.ui.TextDisplay(panel_text),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# Update <t:{int(time.time())}:f>"),
        ]

        container = discord.ui.Container(*items)
        self.add_item(container)


def load_radao_data() -> dict:
    return load_json_dict(DATA_FILE)


def save_radao_data(data: dict):
    save_json_dict(DATA_FILE, data)


class RadaoCog(commands.Cog):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.radao_data: dict = load_radao_data()
        self.temp_saved_roles: dict[int, list[int]] = {}
        self.active_timers: dict[int, tuple[int, asyncio.Task]] = {}

    def _cancel_radao_timer(self, member_id: int) -> None:
        entry = self.active_timers.pop(member_id, None)
        if entry is None:
            return
        _, task = entry
        current_task = None
        try:
            current_task = asyncio.current_task()
        except RuntimeError:
            pass
        if task is not current_task and not task.done():
            task.cancel()

    def _schedule_radao_timer(
        self,
        guild: discord.Guild,
        member_id: int,
        end_timestamp: int,
    ) -> None:
        existing = self.active_timers.get(member_id)
        if existing is not None:
            existing_end, existing_task = existing
            if not existing_task.done() and existing_end == int(end_timestamp):
                return
            if not existing_task.done():
                existing_task.cancel()

        remaining = max(0, int(end_timestamp) - int(time.time()))
        task = asyncio.create_task(
            self.resume_radao_timer(
                guild,
                member_id,
                remaining,
                expected_end_timestamp=int(end_timestamp),
            )
        )
        self.active_timers[member_id] = (int(end_timestamp), task)

    def add_radao_member(
        self,
        member_id: int,
        reason: str,
        end_timestamp: int | None,
        saved_roles: list[int],
        expire_action: str | None = None,
    ):
        data = {
            "reason": reason,
            "end_timestamp": end_timestamp,
            "saved_roles": saved_roles,
            "permanent": end_timestamp is None,
        }
        if expire_action:
            data["expire_action"] = expire_action
        self.radao_data[str(member_id)] = data
        save_radao_data(self.radao_data)
        if end_timestamp is None:
            self._cancel_radao_timer(member_id)

    def remove_radao_member(self, member_id: int):
        self._cancel_radao_timer(member_id)
        if str(member_id) in self.radao_data:
            del self.radao_data[str(member_id)]
            save_radao_data(self.radao_data)

    async def delete_radao_channel(self, guild: discord.Guild, member_id: int):
        channel = self.find_radao_channel(guild, member_id)
        if not channel:
            return
        try:
            await channel.delete()
        except Exception:
            pass

    async def ban_expired_radao_member(self, guild: discord.Guild, member_id: int) -> bool:
        member = guild.get_member(member_id)
        target = member or discord.Object(id=member_id)
        try:
            await guild.ban(target, reason=AUTOBAN_EXPIRED_BAN_REASON)
        except discord.Forbidden as e:
            print(f"[RadaoCog] Không đủ quyền ban autoban member {member_id}: {e}")
            return False
        except discord.HTTPException as e:
            print(f"[RadaoCog] Discord API lỗi khi ban autoban member {member_id}: {e}")
            return False

        await self.delete_radao_channel(guild, member_id)
        self.temp_saved_roles.pop(member_id, None)
        self.remove_radao_member(member_id)
        return True

    async def handle_expired_radao(
        self,
        guild: discord.Guild,
        member_id: int,
        info: dict | None = None,
    ):
        info = info or self.radao_data.get(str(member_id), {})
        if not info:
            return

        if info.get("expire_action") == RADAO_EXPIRE_ACTION_BAN:
            await self.ban_expired_radao_member(guild, member_id)
            return

        member = guild.get_member(member_id)
        if member:
            role_radao = guild.get_role(config.TARGET_ROLE_ID)
            saved = info.get("saved_roles", [])
            roles_to_add = role_ids_to_roles(guild, saved)
            roles_to_remove = [role_radao] if role_radao and role_radao in member.roles else []
            try:
                await apply_role_update(
                    member,
                    roles_to_add=roles_to_add,
                    roles_to_remove=roles_to_remove,
                    reason="Radao expired",
                )
            except Exception:
                pass
            await self.delete_radao_channel(guild, member_id)
        self.remove_radao_member(member_id)

    async def restore_roles(
        self,
        guild: discord.Guild,
        member: discord.Member,
        roles_to_remove: list[discord.Role] | None = None,
    ):
        if member.id in self.temp_saved_roles:
            role_ids = self.temp_saved_roles[member.id]
            del self.temp_saved_roles[member.id]
        else:
            info = self.radao_data.get(str(member.id), {})
            role_ids = info.get("saved_roles", [])

        roles_to_add = role_ids_to_roles(guild, role_ids)
        try:
            await apply_role_update(
                member,
                roles_to_add=roles_to_add,
                roles_to_remove=roles_to_remove or (),
                reason="Radao restore roles",
            )
        except Exception:
            pass

    async def release_member(self, guild: discord.Guild, member: discord.Member) -> bool:
        role_radao = guild.get_role(config.TARGET_ROLE_ID)
        if not role_radao or role_radao not in member.roles:
            return False

        self._cancel_radao_timer(member.id)
        await self.restore_roles(guild, member, roles_to_remove=[role_radao])
        self.remove_radao_member(member.id)

        category = guild.get_channel(config.TARGET_CATEGORY_ID)
        if category:
            for channel in category.text_channels:
                if str(member.id) in (channel.topic or "") or str(member.id) in channel.name:
                    await channel.delete()

        return True

    async def rescue_member(self, guild: discord.Guild, member: discord.Member) -> tuple[bool, bool]:
        radao_released = await self.release_member(guild, member)

        nhapkho_cog = self.bot.get_cog("NhapKhoCog")
        if nhapkho_cog is None:
            return radao_released, False

        nhapkho_released = await nhapkho_cog.release_member(guild, member)
        return radao_released, nhapkho_released

    async def perform_radao(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        seconds: int,
        period: str,
        reason: str,
    ):
        return await self.perform_radao_for_member(
            interaction.guild,
            member,
            seconds,
            period,
            reason,
            moderator=interaction.user,
        )

    async def perform_permanent_radao(
        self,
        guild: discord.Guild,
        member: discord.Member,
        reason: str,
        *,
        notice_reason: str | None = None,
    ):
        return await self.perform_radao_for_member(
            guild,
            member,
            None,
            None,
            reason,
            notice_reason=notice_reason,
        )

    async def perform_autoban_radao(
        self,
        guild: discord.Guild,
        member: discord.Member,
        seconds: int,
        reason: str,
        *,
        notice_reason: str | None = None,
    ):
        return await self.perform_radao_for_member(
            guild,
            member,
            seconds,
            "7d",
            reason,
            notice_reason=notice_reason,
            expire_action=RADAO_EXPIRE_ACTION_BAN,
        )

    def find_radao_channel(self, guild: discord.Guild, member_id: int):
        category = guild.get_channel(config.TARGET_CATEGORY_ID)
        if not category:
            return None
        for channel in category.text_channels:
            if str(member_id) in (channel.topic or "") or str(member_id) in channel.name:
                return channel
        return None

    async def perform_radao_for_member(
        self,
        guild: discord.Guild,
        member: discord.Member,
        seconds: int | None,
        period: str | None,
        reason: str,
        *,
        notice_reason: str | None = None,
        expire_action: str | None = None,
        moderator: discord.Member | None = None,
    ):
        now = int(time.time())
        permanent = duration_exceeds_discord_timestamp(seconds, now=now)
        role_radao = guild.get_role(config.TARGET_ROLE_ID)
        category = guild.get_channel(config.TARGET_CATEGORY_ID)

        if not role_radao or not category:
            return None

        removable_role_ids = roles_to_remove_ids()
        roles_to_remove = [r for r in member.roles if r.id in removable_role_ids]
        existing_info = self.radao_data.get(str(member.id), {})
        saved_role_ids = existing_info.get("saved_roles") or [
            r.id for r in roles_to_remove
        ]
        if roles_to_remove:
            self.temp_saved_roles[member.id] = saved_role_ids

        try:
            await apply_role_update(
                member,
                roles_to_add=[role_radao],
                roles_to_remove=roles_to_remove,
                reason=reason,
            )
            if member.voice and member.voice.channel:
                try:
                    await member.move_to(None, reason=f"Ra đảo: {reason}")
                except Exception:
                    pass

            end_time_timestamp = None if permanent else now + seconds

            self.add_radao_member(
                member.id,
                reason,
                end_time_timestamp,
                saved_role_ids,
                expire_action=expire_action,
            )

            channel = self.find_radao_channel(guild, member.id)
            private_channel = moderator is not None or expire_action == RADAO_EXPIRE_ACTION_BAN
            if private_channel:
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(
                        view_channel=False,
                        send_messages=False,
                    ),
                }
                participants = [member, guild.me]
                if moderator is not None:
                    participants.append(moderator)
                participants.extend(
                    role for role_id in allowed_role_ids()
                    if (role := guild.get_role(role_id)) is not None
                )
                participants.extend(
                    guild.get_member(user_id) or discord.Object(id=user_id)
                    for user_id in allowed_user_ids()
                )
                for participant in participants:
                    overwrites[participant] = discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                        read_message_history=True,
                    )
            elif not channel:
                overwrites = dict(category.overwrites)
                overwrites[member] = discord.PermissionOverwrite(
                    read_messages=True,
                    send_messages=True,
                )
                role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)
                if role_nhapkho:
                    overwrites[role_nhapkho] = discord.PermissionOverwrite(
                        read_messages=False,
                    )

            if not channel:
                channel_prefix = "ban-scamer" if expire_action == RADAO_EXPIRE_ACTION_BAN else "dao-khi"
                channel = await guild.create_text_channel(
                    name=f"{channel_prefix}-{member.display_name}",
                    category=category,
                    topic=f"ID: {member.id} | Ra đảo vì: {reason}",
                    overwrites=overwrites,
                )
            elif private_channel:
                await channel.edit(overwrites=overwrites, reason=reason)

            try:
                notice_view = RadaoNoticeView(
                    member,
                    reason,
                    end_timestamp=end_time_timestamp,
                    notice_reason=notice_reason,
                    expire_action=expire_action,
                )
                await channel.send(view=notice_view)
            except Exception:
                if permanent:
                    await channel.send(
                        "\n".join(
                            [
                                f"Chào mừng {member.mention} đến với đảo. Bạn sẽ nằm ở đây cho đến khi nào mod thả bạn.",
                                f"Lý do ra đảo: **{reason}**",
                            ]
                        )
                    )
                else:
                    discord_timestamp = f"<t:{end_time_timestamp}:R>"
                    full_date_timestamp = f"<t:{end_time_timestamp}:F>"
                    action_text = (
                        f"Ban sau {discord_timestamp} ({full_date_timestamp})."
                        if expire_action == RADAO_EXPIRE_ACTION_BAN
                        else f"Về bờ sau {discord_timestamp} ({full_date_timestamp})."
                    )
                    await channel.send(
                        "\n".join(
                            [
                                f"Chào mừng {member.mention} đến với đảo! {action_text}",
                                f"Lý do ra đảo: **{reason}**",
                            ]
                        )
                    )

            if permanent:
                return channel

            self._cancel_radao_timer(member.id)
            try:
                current_task = asyncio.current_task()
            except RuntimeError:
                current_task = None
            if current_task is not None:
                self.active_timers[member.id] = (int(end_time_timestamp), current_task)

            try:
                await asyncio.sleep(seconds)
            except asyncio.CancelledError:
                return channel
            finally:
                existing = self.active_timers.get(member.id)
                if existing and existing[1] is current_task:
                    self.active_timers.pop(member.id, None)

            member_id = member.id
            current_info = self.radao_data.get(str(member_id), {})
            if not current_info or current_info.get("end_timestamp") != end_time_timestamp:
                return channel

            await self.handle_expired_radao(guild, member_id, current_info)
            return channel
        except Exception as e:
            print(f"[RadaoCog] Lỗi quy trình cho {member.id}: {e}")
            return None

    async def resume_radao_timer(
        self,
        guild: discord.Guild,
        member_id: int,
        remaining_seconds: int,
        *,
        expected_end_timestamp: int | None = None,
    ):
        current_task = None
        try:
            current_task = asyncio.current_task()
        except RuntimeError:
            pass
        try:
            await asyncio.sleep(remaining_seconds)
            info = self.radao_data.get(str(member_id), {})
            if not info:
                return
            end_timestamp = info.get("end_timestamp")
            if end_timestamp is None:
                return
            if expected_end_timestamp is not None and int(end_timestamp) != int(expected_end_timestamp):
                return
            if int(end_timestamp) > int(time.time()):
                return

            await self.handle_expired_radao(guild, member_id, info)
        except asyncio.CancelledError:
            return
        finally:
            existing = self.active_timers.get(member_id)
            if existing and existing[1] is current_task:
                self.active_timers.pop(member_id, None)

    @commands.Cog.listener()
    async def on_ready(self):
        guild = self.bot.get_guild(config.MAIN_GUILD_ID.id)
        if not guild:
            return

        now = int(time.time())
        for member_id_str, info in list(self.radao_data.items()):
            member_id = int(member_id_str)
            try:
                end_timestamp = info.get("end_timestamp")
                member = guild.get_member(member_id)

                if end_timestamp is None:
                    if member:
                        role_radao = guild.get_role(config.TARGET_ROLE_ID)
                        if role_radao and role_radao not in member.roles:
                            await apply_role_update(
                                member,
                                roles_to_add=[role_radao],
                                reason="Radao permanent resume",
                            )
                    continue

                remaining = int(end_timestamp) - now
                if remaining <= 0:
                    await self.handle_expired_radao(guild, member_id, info)
                else:
                    if member:
                        role_radao = guild.get_role(config.TARGET_ROLE_ID)
                        if role_radao and role_radao not in member.roles:
                            await apply_role_update(
                                member,
                                roles_to_add=[role_radao],
                                reason="Radao resume",
                            )
                    self._schedule_radao_timer(guild, member_id, int(end_timestamp))
            except Exception as e:
                print(f"[RadaoCog] Lỗi phục hồi án cho {member_id}: {e}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        member_id_str = str(member.id)
        if member_id_str not in self.radao_data:
            return

        info = self.radao_data[member_id_str]
        guild = member.guild
        role_radao = guild.get_role(config.TARGET_ROLE_ID)
        end_timestamp = info.get("end_timestamp")

        if end_timestamp is not None:
            now = int(time.time())
            remaining = int(end_timestamp) - now
            if remaining <= 0:
                await self.handle_expired_radao(guild, member.id, info)
                return

        removable_role_ids = roles_to_remove_ids()
        roles_to_remove = [r for r in member.roles if r.id in removable_role_ids]
        if role_radao or roles_to_remove:
            try:
                await apply_role_update(
                    member,
                    roles_to_add=[role_radao] if role_radao else [],
                    roles_to_remove=roles_to_remove,
                    reason="Rejoin - vẫn đang ra đảo",
                )
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        await self.delete_radao_channel(guild, user.id)

        self.temp_saved_roles.pop(user.id, None)
        self.remove_radao_member(user.id)

    @app_commands.command(
        name="punish", description="Đưa một hoặc nhiều thành viên ra đảo hoặc nhập kho."
    )
    @app_commands.guilds(config.MAIN_GUILD_ID)
    @app_commands.describe(
        muc_phat="Mức phạt",
        monkeys="Một hoặc nhiều tag/ID",
        period="VD: 1s, 1m, 1h, 1d, 1mt, 1y hoặc chuỗi kết hợp",
        reason="Lý do (không bắt buộc)",
    )
    @app_commands.choices(
        muc_phat=[
            app_commands.Choice(name="Ra đảo", value=PUNISHMENT_RADAO),
            app_commands.Choice(name="Nhập kho", value=PUNISHMENT_NHAPKHO),
        ]
    )
    async def punish(
        self,
        interaction: discord.Interaction,
        muc_phat: app_commands.Choice[str],
        monkeys: str,
        period: str,
        reason: str | None = None,
    ):
        if not has_allowed_role(interaction):
            return await interaction.response.send_message(
                "Bạn không có quyền dùng lệnh này.", ephemeral=True
            )

        seconds = convert_time(period)
        if seconds == -1:
            return await interaction.response.send_message(
                "Sai thời gian (vd: 1h30m, 1mt, 1y1d).", ephemeral=True
            )

        targets = parse_monkeys(interaction.guild, monkeys)
        if not targets:
            return await interaction.response.send_message(
                "Không tìm thấy người dùng.", ephemeral=True
            )

        punishment = muc_phat.value
        reason = resolve_punishment_reason(punishment, reason)
        if punishment == PUNISHMENT_RADAO:
            perform_punishment = self.perform_radao
        else:
            nhapkho_cog = self.bot.get_cog("NhapKhoCog")
            if nhapkho_cog is None:
                return await interaction.response.send_message(
                    "Không tìm thấy cog nhập kho.", ephemeral=True
                )
            perform_punishment = nhapkho_cog.perform_nhapkho

        if not await begin_moderation_command(interaction):
            return

        result_lines = []
        reason_notes = []
        duration_text = format_duration_display(seconds, period)
        for member in targets:
            rejection = moderation_target_rejection(interaction, member)
            if rejection:
                if punishment == PUNISHMENT_RADAO and member.id != interaction.user.id:
                    reason_notes.append(rejection)
                else:
                    result_lines.append(rejection)
                continue

            asyncio.create_task(
                perform_punishment(interaction, member, seconds, period, reason)
            )
            if punishment == PUNISHMENT_RADAO:
                result_lines.append(f"Bonk🔨 bà zà mài {member.mention} ra đảo.")
            else:
                result_lines.append(
                    f"{member.mention} đã bị gửi vào <#{config.NHAPKHO_LOG_CHANNEL_ID}>"
                )

        if punishment == PUNISHMENT_RADAO:
            view = RadaoCommandResultView(
                result_lines,
                duration_text=duration_text,
                reason=reason,
                reason_lines=reason_notes,
            )
        else:
            view = NhapKhoCommandResultView(
                result_lines,
                duration_text=duration_text,
                reason=reason,
            )
        await interaction.followup.send(view=view)

    @app_commands.command(
        name="ban", description="Ban khỉ khỏi server."
    )
    @app_commands.guilds(config.MAIN_GUILD_ID)
    @app_commands.describe(user="Member cần ban")
    async def ban(self, interaction: discord.Interaction, user: discord.Member):
        if not has_allowed_role(interaction):
            return await interaction.response.send_message(
                "Bạn không có quyền dùng lệnh này.", ephemeral=True
            )

        if not await begin_moderation_command(interaction):
            return
        try:
            await interaction.guild.ban(user, reason=f"Slash /ban bởi {interaction.user}")
        except discord.Forbidden:
            return await interaction.followup.send(
                view=BanCommandResultView(
                    user,
                    status="Không ban được.",
                    reason="Bot không đủ quyền ban người này. Hãy kiểm tra role bot và quyền Ban Members.",
                )
            )
        await interaction.followup.send(view=BanCommandResultView(user))

    @app_commands.command(
        name="giaicuu", description="Giải cứu khỉ khỏi đảo hoặc vườn thú."
    )
    @app_commands.guilds(config.MAIN_GUILD_ID)
    @app_commands.describe(monkeys="Tag hoặc ID")
    async def giaicuu(self, interaction: discord.Interaction, monkeys: str):
        if not has_allowed_role(interaction):
            return await interaction.response.send_message(
                "Bạn không có quyền dùng lệnh này.", ephemeral=True
            )

        nhapkho_cog = self.bot.get_cog("NhapKhoCog")
        if nhapkho_cog is None:
            return await interaction.response.send_message(
                "Không tìm thấy cog nhập kho.", ephemeral=True
            )

        targets = parse_monkeys(interaction.guild, monkeys)
        if not targets:
            return await interaction.response.send_message(
                "Không tìm thấy ai.", ephemeral=True
            )

        await interaction.response.defer()
        msg = []
        for m in targets:
            radao_released, nhapkho_released = await self.rescue_member(
                interaction.guild, m
            )
            if radao_released and nhapkho_released:
                msg.append(f"Đã giải cứu {m.mention} khỏi đảo và vườn thú.")
            elif radao_released:
                msg.append(f"Đã đưa {m.mention} về bờ.")
            elif nhapkho_released:
                msg.append(f"{m.mention} đã được thả về tự nhiên.")
            else:
                msg.append(f"{m.mention} không bị radao hoặc nhapkho.")
        await interaction.followup.send(view=GiaicuuCommandResultView(msg))


async def setup(bot: commands.Bot):
    await bot.add_cog(RadaoCog(bot))

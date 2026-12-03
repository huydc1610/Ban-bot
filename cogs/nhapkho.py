import discord
from discord.ext import commands
import asyncio
import os
import time

import config
from cogs.common import (
    apply_role_update,
    duration_exceeds_discord_timestamp,
    format_discord_end_time,
    format_duration_display,
    load_json_dict,
    role_ids_to_roles,
    roles_to_remove_ids,
    save_json_dict,
)

DATA_FILE = os.path.join(config.DATA_DIR, "nhapkho_data.json")


class NhapKhoNoticeView(discord.ui.LayoutView):
    PANEL_TITLE = "## THÔNG BÁO NHẬP KHO\n"

    def __init__(
        self,
        member: discord.Member,
        reason: str,
        *,
        duration_text: str,
        end_time_text: str,
    ):
        super().__init__(timeout=None)

        panel_text = (
            "### 👤 ĐỐI TƯỢNG\n"
            f"> {member.mention}\n"
            "### ⏳ HÃY CÙNG ĐẾM NGƯỢC\n"
            f"> **{end_time_text}**\n"
            "### 📝 LÝ DO\n"
            f"> **{reason}**\n"
        )

        items = [
            discord.ui.TextDisplay(self.PANEL_TITLE),
            discord.ui.Separator(),
            discord.ui.TextDisplay(panel_text),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# Update <t:{int(time.time())}:f>"),
        ]

        container = discord.ui.Container(*items)
        self.add_item(container)


class NhapKhoCommandResultView(discord.ui.LayoutView):
    PANEL_TITLE = "## TIẾN HÀNH NHẬP KHO\n"

    def __init__(self, result_lines: list[str], *, duration_text: str, reason: str):
        super().__init__(timeout=None)

        result_text = "\n".join(f"> {line}" for line in result_lines)
        panel_text = (
            "### 👤 ĐỐI TƯỢNG\n"
            f"{result_text}\n"
            "### ⏳ THỜI GIAN\n"
            f"> **{duration_text}**\n"
            "### 📝 LÝ DO\n"
            f"> **{reason}**\n"
        )
        items = [
            discord.ui.TextDisplay(self.PANEL_TITLE),
            discord.ui.Separator(),
            discord.ui.TextDisplay(panel_text),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"-# Update <t:{int(time.time())}:f>"),
        ]

        container = discord.ui.Container(*items)
        self.add_item(container)


def load_nhapkho_data() -> dict:
    return load_json_dict(DATA_FILE)


def save_nhapkho_data(data: dict):
    save_json_dict(DATA_FILE, data)


class NhapKhoCog(commands.Cog):

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.nhapkho_data: dict = load_nhapkho_data()
        self.temp_saved_roles: dict[int, list[int]] = {}
        self.active_timers: dict[int, tuple[int, asyncio.Task]] = {}

    def _cancel_nhapkho_timer(self, member_id: int) -> None:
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

    def _schedule_nhapkho_timer(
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
            self.resume_nhapkho_timer(
                guild,
                member_id,
                remaining,
                expected_end_timestamp=int(end_timestamp),
            )
        )
        self.active_timers[member_id] = (int(end_timestamp), task)

    def add_nhapkho_member(
        self, member_id: int, reason: str, end_timestamp: int | None, saved_roles: list[int],
        log_message_id: int = None,
    ):
        self.nhapkho_data[str(member_id)] = {
            "reason": reason,
            "end_timestamp": end_timestamp,
            "saved_roles": saved_roles,
            "log_message_id": log_message_id,
        }
        save_nhapkho_data(self.nhapkho_data)
        if end_timestamp is None:
            self._cancel_nhapkho_timer(member_id)

    def remove_nhapkho_member(self, member_id: int):
        self._cancel_nhapkho_timer(member_id)
        if str(member_id) in self.nhapkho_data:
            del self.nhapkho_data[str(member_id)]
            save_nhapkho_data(self.nhapkho_data)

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
            info = self.nhapkho_data.get(str(member.id), {})
            role_ids = info.get("saved_roles", [])

        roles_to_add = role_ids_to_roles(guild, role_ids)
        try:
            await apply_role_update(
                member,
                roles_to_add=roles_to_add,
                roles_to_remove=roles_to_remove or (),
                reason="Nhap kho restore roles",
            )
        except Exception:
            pass

    async def release_member(self, guild: discord.Guild, member: discord.Member) -> bool:
        role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)
        if not role_nhapkho or role_nhapkho not in member.roles:
            return False

        self._cancel_nhapkho_timer(member.id)
        await self.restore_roles(guild, member, roles_to_remove=[role_nhapkho])
        await self._delete_log_message(guild, member.id)
        self.remove_nhapkho_member(member.id)
        return True

    async def perform_nhapkho(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        seconds: int,
        period: str,
        reason: str,
    ):
        guild = interaction.guild
        role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)

        if not role_nhapkho:
            return

        removable_role_ids = roles_to_remove_ids()
        roles_to_remove = [r for r in member.roles if r.id in removable_role_ids]
        saved_role_ids = [r.id for r in roles_to_remove]
        if roles_to_remove:
            self.temp_saved_roles[member.id] = saved_role_ids

        try:
            await apply_role_update(
                member,
                roles_to_add=[role_nhapkho],
                roles_to_remove=roles_to_remove,
                reason=reason,
            )

            if member.voice and member.voice.channel:
                try:
                    await member.move_to(None, reason=f"Nhập kho: {reason}")
                except Exception:
                    pass

            now = int(time.time())
            permanent = duration_exceeds_discord_timestamp(seconds, now=now)
            end_time_timestamp = None if permanent else now + seconds
            discord_timestamp = format_discord_end_time(end_time_timestamp)
            duration_text = format_duration_display(seconds, period, now=now)
            log_msg = None
            log_channel = guild.get_channel(config.NHAPKHO_LOG_CHANNEL_ID)
            if log_channel:
                try:
                    log_msg = await log_channel.send(
                        view=NhapKhoNoticeView(
                            member,
                            reason,
                            duration_text=duration_text,
                            end_time_text=discord_timestamp,
                        )
                    )
                except Exception:
                    log_msg = await log_channel.send(
                        f"{member.mention} vào kho trong {duration_text} (ra kho sau {discord_timestamp}) - lý do: {reason}"
                    )

            self.add_nhapkho_member(
                member.id, reason, end_time_timestamp, saved_role_ids,
                log_message_id=log_msg.id if log_msg else None,
            )

            if permanent:
                return

            self._cancel_nhapkho_timer(member.id)
            try:
                current_task = asyncio.current_task()
            except RuntimeError:
                current_task = None
            if current_task is not None:
                self.active_timers[member.id] = (int(end_time_timestamp), current_task)

            try:
                await asyncio.sleep(seconds)
            except asyncio.CancelledError:
                return
            finally:
                existing = self.active_timers.get(member.id)
                if existing and existing[1] is current_task:
                    self.active_timers.pop(member.id, None)

            member_id = member.id
            current_info = self.nhapkho_data.get(str(member_id), {})
            if not current_info or current_info.get("end_timestamp") != end_time_timestamp:
                return

            await self._delete_log_message(guild, member_id)
            member = guild.get_member(member_id)
            if member:
                await self.restore_roles(
                    guild, member, roles_to_remove=[role_nhapkho]
                )
            self.remove_nhapkho_member(member_id)
        except Exception as e:
            print(f"[NhapKhoCog] Lỗi quy trình cho {member.id}: {e}")

    async def _delete_log_message(self, guild: discord.Guild, member_id: int):
        info = self.nhapkho_data.get(str(member_id), {})
        log_msg_id = info.get("log_message_id")
        if log_msg_id:
            log_channel = guild.get_channel(config.NHAPKHO_LOG_CHANNEL_ID)
            if log_channel:
                try:
                    log_msg = log_channel.get_partial_message(log_msg_id)
                    await log_msg.delete()
                except Exception:
                    pass

    async def _expire_nhapkho_entry(self, guild: discord.Guild, member_id: int, info: dict):
        await self._delete_log_message(guild, member_id)
        member = guild.get_member(member_id)
        if member:
            role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)
            saved = info.get("saved_roles", [])
            roles_to_add = role_ids_to_roles(guild, saved)
            roles_to_remove = [
                role_nhapkho
            ] if role_nhapkho and role_nhapkho in member.roles else []
            try:
                await apply_role_update(
                    member,
                    roles_to_add=roles_to_add,
                    roles_to_remove=roles_to_remove,
                    reason="Nhap kho expired",
                )
            except Exception as e:
                print(f"[NhapKhoCog] Lỗi trả role khi hết hạn cho {member_id}: {e}")
        self.remove_nhapkho_member(member_id)

    async def resume_nhapkho_timer(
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
            info = self.nhapkho_data.get(str(member_id), {})
            if not info:
                return
            end_timestamp = info.get("end_timestamp")
            if end_timestamp is None:
                return
            if expected_end_timestamp is not None and int(end_timestamp) != int(expected_end_timestamp):
                return
            if int(end_timestamp) > int(time.time()):
                return

            await self._expire_nhapkho_entry(guild, member_id, info)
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
        for member_id_str, info in list(self.nhapkho_data.items()):
            member_id = int(member_id_str)
            try:
                end_timestamp = info.get("end_timestamp")
                remaining = None if end_timestamp is None else int(end_timestamp) - now
                member = guild.get_member(member_id)

                if end_timestamp is None:
                    if member:
                        role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)
                        if role_nhapkho and role_nhapkho not in member.roles:
                            await apply_role_update(
                                member,
                                roles_to_add=[role_nhapkho],
                                reason="Nhap kho permanent resume",
                            )
                    continue

                if remaining <= 0:
                    await self._expire_nhapkho_entry(guild, member_id, info)
                else:
                    if member:
                        role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)
                        if role_nhapkho and role_nhapkho not in member.roles:
                            await apply_role_update(
                                member,
                                roles_to_add=[role_nhapkho],
                                reason="Nhap kho resume",
                            )
                    self._schedule_nhapkho_timer(guild, member_id, int(end_timestamp))
            except Exception as e:
                print(f"[NhapKhoCog] Lỗi phục hồi án cho {member_id}: {e}")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        member_id_str = str(member.id)
        if member_id_str not in self.nhapkho_data:
            return

        info = self.nhapkho_data[member_id_str]
        guild = member.guild
        role_nhapkho = guild.get_role(config.NHAPKHO_ROLE_ID)
        now = int(time.time())
        end_timestamp = info.get("end_timestamp")
        remaining = None if end_timestamp is None else end_timestamp - now

        if end_timestamp is not None and remaining <= 0:
            self.remove_nhapkho_member(member.id)
            return

        removable_role_ids = roles_to_remove_ids()
        roles_to_remove = [r for r in member.roles if r.id in removable_role_ids]
        if role_nhapkho or roles_to_remove:
            try:
                await apply_role_update(
                    member,
                    roles_to_add=[role_nhapkho] if role_nhapkho else [],
                    roles_to_remove=roles_to_remove,
                    reason="Rejoin - vẫn đang nhập kho",
                )
            except Exception:
                pass

async def setup(bot: commands.Bot):
    await bot.add_cog(NhapKhoCog(bot))

import discord
from discord.ext import commands, tasks
from datetime import datetime, timezone, timedelta
import config

class AutoKick(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._kicked_sessions: dict[int, object] = {}
        self.check_and_kick.start()

    def cog_unload(self):
        self.check_and_kick.cancel()

    @tasks.loop(hours=1)
    async def check_and_kick(self):
        await self.bot.wait_until_ready()

        if not config.AUTO_KICK_ROLE_ID or not config.MAIN_GUILD_ID:
            return

        guild_id = config.MAIN_GUILD_ID.id if isinstance(config.MAIN_GUILD_ID, discord.Object) else config.MAIN_GUILD_ID
        guild = self.bot.get_guild(guild_id)

        if not guild:
            return

        role_to_check = guild.get_role(config.AUTO_KICK_ROLE_ID)
        if not role_to_check:
            return

        log_channel = None
        if config.CHANNEL_LOGS_BOT:
            log_channel = guild.get_channel(config.CHANNEL_LOGS_BOT)

        current_members = {member.id: member.joined_at for member in guild.members}
        for member_id, joined_at in list(self._kicked_sessions.items()):
            if member_id not in current_members or current_members[member_id] != joined_at:
                self._kicked_sessions.pop(member_id, None)

        now = datetime.now(timezone.utc)
        threshold = timedelta(days=config.AUTO_KICK_DAYS)

        kicked_count = 0
        error_count = 0
        seen_member_ids: set[int] = set()

        for member in guild.members:
            if member.id in seen_member_ids:
                continue
            seen_member_ids.add(member.id)

            if role_to_check not in member.roles:
                continue
            if not member.joined_at or (now - member.joined_at) <= threshold:
                continue
            if self._kicked_sessions.get(member.id) == member.joined_at:
                continue

            try:
                await member.kick(reason=f"Auto-kick: Quá {config.AUTO_KICK_DAYS} ngày không verify")
                self._kicked_sessions[member.id] = member.joined_at
                kicked_count += 1

                if log_channel:
                    try:
                        embed = discord.Embed(
                            title="AUTO-KICK",
                            description=f"Đã sút {member.mention} (`{member.id}`) ra khỏi server",
                            color=discord.Color.red()
                        )
                        embed.add_field(name="Lý do", value=f"Quá {config.AUTO_KICK_DAYS} ngày không verify", inline=False)
                        embed.add_field(name="Ngày tham gia", value=f"<t:{int(member.joined_at.timestamp())}:D>", inline=False)
                        await log_channel.send(embed=embed)
                    except Exception as e:
                        print(f"[AutoKick] Lỗi gửi log kick cho {member.name} ({member.id}): {e}")
            except discord.Forbidden:
                error_count += 1
                print(f"[AutoKick] Lỗi: Không đủ quyền để kick {member.name} ({member.id})")
            except Exception as e:
                error_count += 1
                print(f"[AutoKick] Lỗi khi kick {member.name} ({member.id}): {e}")

        if kicked_count > 0 or error_count > 0:
            print(f"[AutoKick] cycle: actions={kicked_count} errors={error_count}")

async def setup(bot: commands.Bot):
    await bot.add_cog(AutoKick(bot))

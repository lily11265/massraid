# ============= main.py (Discord Bot) =============
import discord
from discord.ext import commands
import asyncio
import os
from dotenv import load_dotenv
import redis
import json
from datetime import datetime

# 환경 변수 로드
load_dotenv()

# Redis 클라이언트 (웹 대시보드와 통신)
redis_client = redis.Redis(host='localhost', port=6379, decode_responses=True)

# 봇 설정
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True

class HexBot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=['!', '.', '/'],
            intents=intents,
            help_command=None
        )
        self.redis_client = redis_client
    
    async def sync_to_web(self, guild_id: int, data_type: str, data: dict):
        """웹 대시보드에 데이터 동기화"""
        key = f"{data_type}:{guild_id}"
        self.redis_client.setex(key, 3600, json.dumps(data))
        
        # WebSocket 이벤트 발행
        self.redis_client.publish(
            f"updates:{guild_id}",
            json.dumps({
                'type': data_type,
                'data': data,
                'timestamp': datetime.now().isoformat()
            })
        )

bot = HexBot()

@bot.event
async def on_ready():
    print(f'✅ {bot.user} 로그인 완료!')
    print(f'📊 {len(bot.guilds)}개 서버에서 활동 중')
    
    # 상태 메시지
    await bot.change_presence(
        activity=discord.Game(name="!hex help | 2.5D Hex System")
    )
    
    # Cog 로드
    await load_extensions()

async def load_extensions():
    """Cog 로드"""
    cogs = ['hex_movement_cog']  # 위에서 만든 파일
    
    for cog in cogs:
        try:
            await bot.load_extension(cog)
            print(f'✅ {cog} 로드 완료')
        except Exception as e:
            print(f'❌ {cog} 로드 실패: {e}')

@bot.command(name='reload')
@commands.is_owner()
async def reload_cog(ctx, cog_name: str = None):
    """Cog 리로드"""
    if cog_name:
        try:
            await bot.reload_extension(cog_name)
            await ctx.send(f'✅ {cog_name} 리로드 완료')
        except Exception as e:
            await ctx.send(f'❌ 리로드 실패: {e}')

# 봇 실행
if __name__ == "__main__":
    TOKEN = os.getenv('DISCORD_BOT_TOKEN')
    if TOKEN:
        bot.run(TOKEN)
    else:
        print("❌ DISCORD_BOT_TOKEN을 설정하세요")
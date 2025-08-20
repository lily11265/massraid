import discord
from discord.ext import commands
from typing import Dict, List, Tuple, Optional, Set
import math
from dataclasses import dataclass, field
from enum import Enum
import asyncio
from datetime import datetime
import json

# ============= 육각형 좌표 시스템 (Cube Coordinates) =============
@dataclass
class HexCoordinate:
    """
    큐브 좌표계 기반 육각형 좌표
    육각형 모양의 그리드를 위한 좌표 시스템
    """
    q: int  # 열
    r: int  # 행
    s: int  # q + r + s = 0 제약
    layer: int  # 층
    
    def __post_init__(self):
        # 큐브 좌표 제약 확인
        assert self.q + self.r + self.s == 0, f"Invalid hex coordinate: q={self.q}, r={self.r}, s={self.s}"
    
    @classmethod
    def from_qr(cls, q: int, r: int, layer: int = 0):
        """q, r로부터 생성"""
        return cls(q=q, r=r, s=-q-r, layer=layer)
    
    def get_notation(self) -> str:
        """사용자 친화적 표기법 생성 (A1, B2 등)"""
        # 육각형 그리드에서의 offset 좌표 계산
        col = self.q + (self.r - (self.r & 1)) // 2
        row = self.r
        
        # 중앙을 기준으로 조정
        col_offset = col + 5  # 중앙을 5로 설정 (반경 5 기준)
        row_offset = row + 5
        
        if 0 <= col_offset <= 10:
            col_letter = chr(65 + col_offset)  # A-K
            return f"{col_letter}{row_offset + 1}"
        return f"({self.q},{self.r})"
    
    @classmethod
    def from_notation(cls, notation: str, layer: int) -> Optional['HexCoordinate']:
        """표기법에서 좌표로 변환"""
        try:
            notation = notation.upper().strip()
            
            # 열 문자 추출
            col_letter = notation[0]
            if not col_letter.isalpha():
                return None
            col_offset = ord(col_letter) - 65
            
            # 행 숫자 추출
            row_str = notation[1:]
            if not row_str.isdigit():
                return None
            row_offset = int(row_str) - 1
            
            # offset을 큐브 좌표로 변환
            col = col_offset - 5
            row = row_offset - 5
            
            # offset to cube conversion
            q = col - (row - (row & 1)) // 2
            r = row
            s = -q - r
            
            return cls(q=q, r=r, s=s, layer=layer)
        except:
            return None
    
    def get_distance_to(self, other: 'HexCoordinate') -> int:
        """다른 헥스까지의 거리 (같은 층)"""
        return (abs(self.q - other.q) + abs(self.r - other.r) + abs(self.s - other.s)) // 2
    
    def get_3d_distance(self, other: 'HexCoordinate') -> float:
        """3D 거리 (층 포함)"""
        hex_dist = self.get_distance_to(other)
        layer_dist = abs(self.layer - other.layer)
        return math.sqrt(hex_dist**2 + layer_dist**2)
    
    def get_neighbors(self, include_layers: bool = False) -> List['HexCoordinate']:
        """인접 헥스 반환"""
        neighbors = []
        
        # 6방향 이웃 (큐브 좌표)
        directions = [
            (1, -1, 0), (1, 0, -1), (0, 1, -1),
            (-1, 1, 0), (-1, 0, 1), (0, -1, 1)
        ]
        
        for dq, dr, ds in directions:
            try:
                neighbors.append(HexCoordinate(
                    self.q + dq, self.r + dr, self.s + ds, self.layer
                ))
            except AssertionError:
                continue
        
        # 층간 이동 포함
        if include_layers:
            # 위아래 층 같은 위치
            try:
                neighbors.append(HexCoordinate(self.q, self.r, self.s, self.layer + 1))
                if self.layer > 0:
                    neighbors.append(HexCoordinate(self.q, self.r, self.s, self.layer - 1))
            except:
                pass
            
            # 위아래 층 인접 위치
            for dq, dr, ds in directions:
                try:
                    neighbors.append(HexCoordinate(
                        self.q + dq, self.r + dr, self.s + ds, self.layer + 1
                    ))
                    if self.layer > 0:
                        neighbors.append(HexCoordinate(
                            self.q + dq, self.r + dr, self.s + ds, self.layer - 1
                        ))
                except AssertionError:
                    continue
        
        return neighbors
    
    def to_tuple(self) -> Tuple[int, int, int, int]:
        return (self.q, self.r, self.s, self.layer)
    
    def __str__(self):
        return f"{self.get_notation()}L{self.layer}"
    
    def __hash__(self):
        return hash(self.to_tuple())
    
    def __eq__(self, other):
        if isinstance(other, HexCoordinate):
            return self.to_tuple() == other.to_tuple()
        return False

# ============= 이동 타입 =============
class MovementType(Enum):
    WALK = "walk"           # 일반 이동 (같은 층)
    CLIMB = "climb"         # 수직 이동
    JUMP = "jump"           # 건너뛰기
    DIAGONAL = "diagonal"   # 대각선 층간 이동

@dataclass
class MovementCost:
    """이동 타입별 비용"""
    walk: float = 1.0
    climb: float = 2.0
    jump: float = 1.5
    diagonal: float = 1.5

# ============= 헥스 셀 =============
@dataclass
class HexCell:
    """각 헥스 셀 정보"""
    coordinate: HexCoordinate
    is_obstacle: bool = False
    occupant: Optional[str] = None
    
    def is_passable(self) -> bool:
        """통과 가능 여부"""
        return not self.is_obstacle and self.occupant is None
    
    def can_stand(self) -> bool:
        """서있을 수 있는지"""
        return not self.is_obstacle

# ============= 육각형 그리드 =============
class HexagonGrid:
    """육각형 모양의 그리드"""
    
    def __init__(self, radius: int = 5, layers: int = 3):
        self.radius = radius  # 중심에서 가장자리까지의 거리
        self.layers = layers
        self.cells: Dict[Tuple[int, int, int, int], HexCell] = {}
        self.players: Dict[str, HexCoordinate] = {}
        self.movement_costs = MovementCost()
        self.initialize_grid()
    
    def initialize_grid(self):
        """육각형 모양 그리드 초기화"""
        for layer in range(self.layers):
            # 육각형 모양으로 셀 생성
            for q in range(-self.radius, self.radius + 1):
                for r in range(-self.radius, self.radius + 1):
                    s = -q - r
                    # 육각형 경계 확인
                    if abs(q) <= self.radius and abs(r) <= self.radius and abs(s) <= self.radius:
                        try:
                            coord = HexCoordinate(q, r, s, layer)
                            self.cells[coord.to_tuple()] = HexCell(coordinate=coord)
                        except AssertionError:
                            continue
    
    def get_cell(self, coord: HexCoordinate) -> Optional[HexCell]:
        """셀 가져오기"""
        return self.cells.get(coord.to_tuple())
    
    def is_valid_coordinate(self, coord: HexCoordinate) -> bool:
        """유효한 좌표인지 확인"""
        if coord.layer < 0 or coord.layer >= self.layers:
            return False
        # 육각형 경계 확인
        return (abs(coord.q) <= self.radius and 
                abs(coord.r) <= self.radius and 
                abs(coord.s) <= self.radius)
    
    def set_obstacle(self, coord: HexCoordinate, is_obstacle: bool = True):
        """장애물 설정"""
        cell = self.get_cell(coord)
        if cell:
            cell.is_obstacle = is_obstacle
    
    def place_player(self, player_id: str, coord: HexCoordinate) -> bool:
        """플레이어 배치"""
        if not self.is_valid_coordinate(coord):
            return False
        
        cell = self.get_cell(coord)
        if not cell or not cell.can_stand():
            return False
        
        # 기존 위치에서 제거
        if player_id in self.players:
            old_coord = self.players[player_id]
            old_cell = self.get_cell(old_coord)
            if old_cell:
                old_cell.occupant = None
        
        # 새 위치에 배치
        if cell.occupant is None:
            cell.occupant = player_id
            self.players[player_id] = coord
            return True
        return False
    
    def get_movement_type(self, from_coord: HexCoordinate, 
                         to_coord: HexCoordinate) -> MovementType:
        """이동 타입 판별"""
        if from_coord.layer == to_coord.layer:
            distance = from_coord.get_distance_to(to_coord)
            if distance == 1:
                return MovementType.WALK
            elif distance == 2:
                return MovementType.JUMP
        else:
            if from_coord.q == to_coord.q and from_coord.r == to_coord.r:
                return MovementType.CLIMB
            else:
                return MovementType.DIAGONAL
        
        return MovementType.WALK
    
    def get_movement_cost(self, from_coord: HexCoordinate, 
                         to_coord: HexCoordinate) -> float:
        """이동 비용 계산"""
        move_type = self.get_movement_type(from_coord, to_coord)
        costs = {
            MovementType.WALK: self.movement_costs.walk,
            MovementType.CLIMB: self.movement_costs.climb,
            MovementType.JUMP: self.movement_costs.jump,
            MovementType.DIAGONAL: self.movement_costs.diagonal
        }
        return costs.get(move_type, 1.0)
    
    def get_layer_view(self, layer: int, viewer_id: Optional[str] = None) -> str:
        """특정 층의 ASCII 뷰 (육각형 모양)"""
        if layer < 0 or layer >= self.layers:
            return "Invalid layer"
        
        lines = []
        lines.append(f"```\n=== Layer {layer} (Hexagon Grid) ===\n")
        
        # 육각형 그리드 출력
        for r in range(-self.radius, self.radius + 1):
            # 들여쓰기로 육각형 모양 표현
            indent = " " * abs(r)
            line = indent
            
            for q in range(-self.radius, self.radius + 1):
                s = -q - r
                if abs(q) <= self.radius and abs(r) <= self.radius and abs(s) <= self.radius:
                    coord = HexCoordinate.from_qr(q, r, layer)
                    cell = self.get_cell(coord)
                    
                    if cell:
                        if cell.occupant:
                            if cell.occupant == viewer_id:
                                symbol = "●"  # 현재 플레이어
                            else:
                                symbol = "○"  # 다른 플레이어
                        elif cell.is_obstacle:
                            symbol = "█"  # 장애물
                        else:
                            symbol = "·"  # 빈 공간
                        line += f" {symbol} "
                    else:
                        line += "   "
            
            if line.strip():
                lines.append(line)
        
        lines.append("```")
        return "\n".join(lines)

# ============= Discord Cog =============
class HexMovementCog(commands.Cog):
    """육각형 그리드 이동 시스템"""
    
    def __init__(self, bot):
        self.bot = bot
        self.sessions: Dict[int, Dict] = {}
    
    def get_session(self, guild_id: int) -> Optional[Dict]:
        """세션 가져오기"""
        return self.sessions.get(guild_id)
    
    def sync_to_redis(self, guild_id: int):
        """Redis에 세션 데이터 동기화"""
        if hasattr(self.bot, 'redis_client') and self.bot.redis_client:
            session = self.sessions.get(guild_id)
            if session:
                grid = session['grid']
                
                # 그리드 데이터 준비
                grid_data = {
                    'radius': grid.radius,
                    'layers': grid.layers,
                    'cells': []
                }
                
                # 셀 정보
                for cell_tuple, cell in grid.cells.items():
                    grid_data['cells'].append({
                        'q': cell.coordinate.q,
                        'r': cell.coordinate.r,
                        's': cell.coordinate.s,
                        'layer': cell.coordinate.layer,
                        'notation': cell.coordinate.get_notation(),
                        'is_obstacle': cell.is_obstacle,
                        'occupant': cell.occupant
                    })
                
                # 플레이어 정보
                players_data = {}
                for user_id, player_info in session['players'].items():
                    players_data[user_id] = {
                        'name': player_info['name'],
                        'position': {
                            'q': player_info['position'].q,
                            'r': player_info['position'].r,
                            's': player_info['position'].s,
                            'layer': player_info['position'].layer,
                            'notation': player_info['position'].get_notation()
                        },
                        'movement_points': player_info['movement_points']
                    }
                
                # Redis에 저장
                try:
                    self.bot.redis_client.setex(
                        f'grid:{guild_id}', 
                        3600, 
                        json.dumps(grid_data)
                    )
                    self.bot.redis_client.setex(
                        f'players:{guild_id}', 
                        3600, 
                        json.dumps(players_data)
                    )
                    
                    # 업데이트 이벤트 발행
                    self.bot.redis_client.publish(
                        f'updates:{guild_id}',
                        json.dumps({
                            'type': 'grid_update',
                            'grid': grid_data,
                            'players': players_data,
                            'timestamp': datetime.now().isoformat()
                        })
                    )
                except Exception as e:
                    print(f"Redis sync error: {e}")
    
    @commands.group(name="hex", aliases=["h", "헥스"])
    async def hex_group(self, ctx):
        """헥스 이동 시스템 메인 명령어"""
        if ctx.invoked_subcommand is None:
            embed = discord.Embed(
                title="🎯 육각형 헥스 그리드 시스템",
                description="육각형 모양의 그리드 시스템",
                color=discord.Color.purple()
            )
            
            embed.add_field(
                name="📋 세션 관리",
                value="`!hex create [반경] [층수]` - 육각형 맵 생성\n"
                      "`!hex end` - 세션 종료\n"
                      "`!hex info` - 정보",
                inline=False
            )
            
            embed.add_field(
                name="🗺️ 맵 설정",
                value="`!hex obstacle [좌표] [층] [on/off]` - 장애물\n"
                      "`!hex view [층]` - 층 보기\n"
                      "`!hex viewall` - 전체 보기",
                inline=False
            )
            
            embed.add_field(
                name="🏃 이동",
                value="`!hex join [이름] [좌표] [층]` - 참가\n"
                      "예: `!hex join 나의캐릭터 C3 0`\n"
                      "`!hex move [좌표] [층]` - 이동\n"
                      "`!hex where` - 현재 위치",
                inline=False
            )
            
            embed.set_footer(text="육각형 그리드 - 중심에서 반경까지")
            await ctx.send(embed=embed)
    
    @hex_group.command(name="create")
    async def create_map(self, ctx, radius: int = 5, layers: int = 3):
        """육각형 맵 생성"""
        guild_id = ctx.guild.id
        
        if guild_id in self.sessions:
            await ctx.send("❌ 이미 진행 중인 세션이 있습니다.")
            return
        
        # 범위 제한
        radius = max(2, min(10, radius))
        layers = max(1, min(10, layers))  # 최대 10층으로 확장
        
        # 새 그리드 생성
        grid = HexagonGrid(radius=radius, layers=layers)
        
        self.sessions[guild_id] = {
            'grid': grid,
            'players': {},
            'created_at': datetime.now(),
            'channel_id': ctx.channel.id
        }
        
        # Redis 동기화
        self.sync_to_redis(guild_id)
        
        # 총 셀 수 계산
        cells_per_layer = 3 * radius * (radius + 1) + 1  # 육각형 셀 개수 공식
        total_cells = cells_per_layer * layers
        
        embed = discord.Embed(
            title="🎯 육각형 맵 생성 완료",
            description=f"육각형 모양의 그리드가 생성되었습니다!",
            color=discord.Color.green()
        )
        embed.add_field(name="반경", value=f"{radius}", inline=True)
        embed.add_field(name="층 수", value=f"{layers}층", inline=True)
        embed.add_field(name="총 셀", value=f"약 {total_cells}개", inline=True)
        
        await ctx.send(embed=embed)
    
    @hex_group.command(name="obstacle")
    async def set_obstacle(self, ctx, coord: str, layer: int, state: str = "on"):
        """장애물 설정"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        hex_coord = HexCoordinate.from_notation(coord, layer)
        if not hex_coord:
            await ctx.send("❌ 잘못된 좌표입니다.")
            return
        
        grid = session['grid']
        is_obstacle = state.lower() in ['on', 'true', '1']
        
        grid.set_obstacle(hex_coord, is_obstacle)
        self.sync_to_redis(ctx.guild.id)
        
        symbol = "🚧 설치" if is_obstacle else "✅ 제거"
        await ctx.send(f"{symbol} 장애물: {coord} 층{layer}")
    
    @hex_group.command(name="join")
    async def join_game(self, ctx, name: str, coord: str, layer: int = 0):
        """게임 참가"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        user_id = str(ctx.author.id)
        
        if user_id in session['players']:
            await ctx.send("❌ 이미 참가 중입니다.")
            return
        
        # 멘션 제거
        name = name.replace('<@', '').replace('>', '').replace('!', '')
        
        hex_coord = HexCoordinate.from_notation(coord, layer)
        if not hex_coord:
            await ctx.send("❌ 잘못된 좌표입니다. 예: `!hex join 이름 C3 0`")
            return
        
        grid = session['grid']
        if not grid.is_valid_coordinate(hex_coord):
            await ctx.send(f"❌ 좌표가 맵 범위를 벗어났습니다. (반경 {grid.radius}, 층 0~{grid.layers-1})")
            return
        
        if grid.place_player(user_id, hex_coord):
            session['players'][user_id] = {
                'name': name,
                'movement_points': 5,
                'position': hex_coord
            }
            
            self.sync_to_redis(ctx.guild.id)
            
            embed = discord.Embed(
                title="✅ 참가 완료",
                description=f"{ctx.author.mention}님이 게임에 참가했습니다!",
                color=discord.Color.green()
            )
            embed.add_field(name="캐릭터", value=name, inline=True)
            embed.add_field(name="시작 위치", value=f"{coord} 층{layer}", inline=True)
            embed.add_field(name="이동력", value="5", inline=True)
            
            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ 해당 위치에 배치할 수 없습니다. (장애물이나 다른 플레이어가 있음)")
    
    @hex_group.command(name="move")
    async def move_player(self, ctx, coord: str, layer: int):
        """플레이어 이동"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        user_id = str(ctx.author.id)
        if user_id not in session['players']:
            await ctx.send("❌ 먼저 참가해야 합니다.")
            return
        
        target = HexCoordinate.from_notation(coord, layer)
        if not target:
            await ctx.send("❌ 잘못된 좌표입니다.")
            return
        
        player_data = session['players'][user_id]
        current = player_data['position']
        grid = session['grid']
        
        # 거리 계산
        distance = current.get_3d_distance(target)
        move_cost = grid.get_movement_cost(current, target)
        
        if move_cost > player_data['movement_points']:
            await ctx.send(f"❌ 이동력 부족 (필요: {move_cost:.1f}, 보유: {player_data['movement_points']})")
            return
        
        if grid.place_player(user_id, target):
            player_data['position'] = target
            player_data['movement_points'] -= move_cost
            
            self.sync_to_redis(ctx.guild.id)
            
            embed = discord.Embed(
                title="🏃 이동 완료",
                description=f"{player_data['name']}이(가) 이동했습니다!",
                color=discord.Color.blue()
            )
            embed.add_field(
                name="이동 경로", 
                value=f"{current.get_notation()}L{current.layer} → {target.get_notation()}L{target.layer}", 
                inline=False
            )
            embed.add_field(name="이동 비용", value=f"{move_cost:.1f}", inline=True)
            embed.add_field(name="남은 이동력", value=f"{player_data['movement_points']:.1f}", inline=True)
            
            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ 이동 실패: 목표 위치를 사용할 수 없습니다.")
    
    @hex_group.command(name="where")
    async def show_position(self, ctx):
        """현재 위치 확인"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        user_id = str(ctx.author.id)
        if user_id not in session['players']:
            await ctx.send("❌ 참가하지 않은 상태입니다.")
            return
        
        player = session['players'][user_id]
        pos = player['position']
        
        embed = discord.Embed(
            title="📍 현재 상태",
            color=discord.Color.gold()
        )
        embed.add_field(name="캐릭터", value=player['name'], inline=True)
        embed.add_field(name="위치", value=f"{pos.get_notation()} 층{pos.layer}", inline=True)
        embed.add_field(name="이동력", value=f"{player['movement_points']:.1f}", inline=True)
        
        await ctx.send(embed=embed)
    
    @hex_group.command(name="view")
    async def view_layer(self, ctx, layer: int = 0):
        """특정 층 보기"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        grid = session['grid']
        user_id = str(ctx.author.id)
        
        if layer < 0 or layer >= grid.layers:
            await ctx.send(f"❌ 유효하지 않은 층입니다. (0~{grid.layers-1})")
            return
        
        view = grid.get_layer_view(layer, user_id)
        
        embed = discord.Embed(
            title=f"🗺️ Layer {layer}",
            description=view,
            color=discord.Color.blue()
        )
        
        # 이 층의 플레이어
        players_on_layer = []
        for pid, pdata in session['players'].items():
            if pdata['position'].layer == layer:
                user = self.bot.get_user(int(pid))
                name = user.name if user else "Unknown"
                pos = pdata['position']
                players_on_layer.append(f"{pdata['name']} @ {pos.get_notation()}")
        
        if players_on_layer:
            embed.add_field(
                name="플레이어",
                value="\n".join(players_on_layer[:10]),
                inline=False
            )
        
        embed.set_footer(text="● 당신 | ○ 다른 플레이어 | █ 장애물 | · 빈 공간")
        
        await ctx.send(embed=embed)
    
    @hex_group.command(name="viewall")
    async def view_all_layers(self, ctx):
        """모든 층 보기"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        grid = session['grid']
        user_id = str(ctx.author.id)
        
        for layer in range(grid.layers):
            view = grid.get_layer_view(layer, user_id)
            
            embed = discord.Embed(
                title=f"Layer {layer}",
                description=view,
                color=[discord.Color.blue(), discord.Color.green(), 
                       discord.Color.purple(), discord.Color.orange(),
                       discord.Color.red()][layer % 5]
            )
            
            await ctx.send(embed=embed)
    
    @hex_group.command(name="info")
    async def session_info(self, ctx):
        """세션 정보"""
        session = self.get_session(ctx.guild.id)
        if not session:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        grid = session['grid']
        
        embed = discord.Embed(
            title="📊 세션 정보",
            color=discord.Color.purple()
        )
        
        embed.add_field(
            name="맵 크기", 
            value=f"반경 {grid.radius} 육각형", 
            inline=True
        )
        embed.add_field(name="층 수", value=f"{grid.layers}층", inline=True)
        embed.add_field(name="참가자", value=f"{len(session['players'])}명", inline=True)
        
        # 플레이어 목록
        if session['players']:
            player_list = []
            for user_id, pdata in list(session['players'].items())[:10]:
                user = self.bot.get_user(int(user_id))
                name = user.name if user else "Unknown"
                pos = pdata['position']
                player_list.append(
                    f"• **{pdata['name']}**\n"
                    f"  위치: {pos.get_notation()}L{pos.layer} | 이동력: {pdata['movement_points']:.1f}"
                )
            
            embed.add_field(
                name="플레이어",
                value="\n".join(player_list),
                inline=False
            )
        
        await ctx.send(embed=embed)
    
    @hex_group.command(name="end")
    @commands.has_permissions(manage_channels=True)
    async def end_session(self, ctx):
        """세션 종료"""
        guild_id = ctx.guild.id
        
        if guild_id not in self.sessions:
            await ctx.send("❌ 활성 세션이 없습니다.")
            return
        
        player_count = len(self.sessions[guild_id]['players'])
        del self.sessions[guild_id]
        
        # Redis 정리
        if hasattr(self.bot, 'redis_client') and self.bot.redis_client:
            try:
                self.bot.redis_client.delete(f'grid:{guild_id}')
                self.bot.redis_client.delete(f'players:{guild_id}')
            except:
                pass
        
        embed = discord.Embed(
            title="🏁 세션 종료",
            description="육각형 그리드 세션이 종료되었습니다.",
            color=discord.Color.red()
        )
        embed.add_field(name="참가자 수", value=f"{player_count}명", inline=True)
        
        await ctx.send(embed=embed)

# Cog 등록
async def setup(bot):
    await bot.add_cog(HexMovementCog(bot))
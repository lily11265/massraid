# web_server.py - 수정된 버전
from flask import Flask, render_template_string, jsonify, request
from flask_socketio import SocketIO, emit, join_room
from flask_cors import CORS
import redis
import json
import threading
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = 'hex-masquerade-secret-key'  # .env에서 로드하는 것이 좋음
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*")

# Redis 연결
try:
    redis_client = redis.Redis(host='localhost', port=6379, decode_responses=True)
    redis_client.ping()  # 연결 테스트
    print("✅ Redis 연결 성공")
except redis.ConnectionError:
    print("⚠️ Redis 연결 실패 - Redis 서버가 실행 중인지 확인하세요")
    redis_client = None

# HTML 템플릿 로드
try:
    with open('dashboard.html', 'r', encoding='utf-8') as f:
        DASHBOARD_HTML = f.read()
except FileNotFoundError:
    print("⚠️ dashboard.html 파일을 찾을 수 없습니다. 기본 템플릿 사용")
    DASHBOARD_HTML = """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Hex Dashboard</title>
    </head>
    <body>
        <h1>Dashboard HTML 파일이 없습니다</h1>
        <p>dashboard.html 파일을 같은 디렉토리에 생성해주세요.</p>
    </body>
    </html>
    """

@app.route('/')
def index():
    """메인 대시보드"""
    return render_template_string(DASHBOARD_HTML)

@app.route('/api/session/<guild_id>')
def get_session(guild_id):
    """세션 데이터 API"""
    if not redis_client:
        return jsonify({'error': 'Redis not connected'}), 500
    
    try:
        grid_data = redis_client.get(f'grid:{guild_id}')
        players_data = redis_client.get(f'players:{guild_id}')
        
        if grid_data:
            return jsonify({
                'grid': json.loads(grid_data),
                'players': json.loads(players_data) if players_data else {}
            })
        return jsonify({'error': 'Session not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/grid/<guild_id>/layer/<int:layer>')
def get_layer(guild_id, layer):
    """특정 층 데이터"""
    if not redis_client:
        return jsonify({'error': 'Redis not connected'}), 500
    
    try:
        grid_data = redis_client.get(f'grid:{guild_id}')
        if grid_data:
            grid = json.loads(grid_data)
            # 특정 층의 셀만 필터링
            layer_cells = [cell for cell in grid.get('cells', []) 
                          if cell.get('layer') == layer]
            return jsonify({'cells': layer_cells})
        return jsonify({'error': 'Grid not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ========== SocketIO 이벤트 핸들러 수정 ==========

@socketio.on('connect')
def handle_connect(auth=None):  # auth 매개변수 추가
    """클라이언트 연결"""
    # request 객체는 flask_socketio에서 자동으로 제공
    sid = request.sid  # SocketIO session ID
    emit('connected', {'status': 'Connected to Hex Server'})
    print(f'✅ Client connected: {sid}')

@socketio.on('disconnect')
def handle_disconnect():
    """클라이언트 연결 해제"""
    sid = request.sid
    print(f'❌ Client disconnected: {sid}')

@socketio.on('join_session')
def handle_join_session(data):
    """세션 룸 참가"""
    guild_id = data.get('guild_id')
    if guild_id:
        room_name = f'guild_{guild_id}'
        join_room(room_name)
        emit('joined_session', {'guild_id': guild_id})
        print(f'📍 Client {request.sid} joined room: {room_name}')
        
        # 현재 세션 데이터 전송
        if redis_client:
            try:
                grid_data = redis_client.get(f'grid:{guild_id}')
                if grid_data:
                    emit('grid_update', json.loads(grid_data))
            except Exception as e:
                print(f'Error loading grid data: {e}')

@socketio.on('request_move')
def handle_move_request(data):
    """웹에서 이동 요청"""
    guild_id = data.get('guild_id')
    
    if not guild_id:
        emit('error', {'message': 'guild_id is required'})
        return
    
    move_data = {
        'user_id': data.get('user_id', 'unknown'),
        'from': data.get('from'),
        'to': data.get('to'),
        'timestamp': datetime.now().isoformat()
    }
    
    # Discord 봇이 처리할 수 있도록 Redis에 저장
    if redis_client:
        try:
            redis_client.rpush(f'pending_moves:{guild_id}', json.dumps(move_data))
            # 다른 클라이언트들에게 알림
            socketio.emit('move_requested', move_data, room=f'guild_{guild_id}')
            print(f'🏃 Move requested: {move_data}')
        except Exception as e:
            emit('error', {'message': f'Failed to save move: {e}'})
    else:
        emit('error', {'message': 'Redis not connected'})

# ========== Redis Pub/Sub 리스너 ==========

def redis_listener():
    """Redis pub/sub 리스너"""
    if not redis_client:
        print("⚠️ Redis listener not started - Redis not connected")
        return
    
    try:
        pubsub = redis_client.pubsub()
        pubsub.psubscribe('updates:*')
        print("📡 Redis listener started")
        
        for message in pubsub.listen():
            if message['type'] == 'pmessage':
                try:
                    channel = message['channel']
                    guild_id = channel.split(':')[1] if ':' in channel else None
                    
                    if guild_id and message['data']:
                        data = json.loads(message['data'])
                        # WebSocket으로 브로드캐스트
                        socketio.emit('update', data, room=f'guild_{guild_id}')
                        print(f'📤 Broadcasting update to guild_{guild_id}')
                except Exception as e:
                    print(f'Error in Redis listener: {e}')
    except Exception as e:
        print(f'Redis listener error: {e}')

# Redis 리스너 스레드 시작 (Redis가 연결된 경우에만)
if redis_client:
    listener_thread = threading.Thread(target=redis_listener)
    listener_thread.daemon = True
    listener_thread.start()

# ========== 에러 핸들러 ==========

@socketio.on_error_default
def default_error_handler(e):
    """기본 에러 핸들러"""
    print(f'SocketIO Error: {e}')
    return {'error': str(e)}

@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Not found'}), 404

@app.errorhandler(500)
def server_error(e):
    return jsonify({'error': 'Internal server error'}), 500

# ========== 메인 실행 ==========

if __name__ == '__main__':
    print("""
    ╔══════════════════════════════════════╗
    ║   2.5D Hex Movement System Server    ║
    ╠══════════════════════════════════════╣
    ║  Server: http://localhost:5000        ║
    ║  Redis:  localhost:6379               ║
    ╚══════════════════════════════════════╝
    """)
    
    # 개발 모드로 실행
    socketio.run(app, 
                 debug=True, 
                 port=5000, 
                 host='0.0.0.0',  # 외부 접속 허용
                 use_reloader=False)  # 파일 변경시 자동 재시작 비활성화
# app.py (replace your current file with this)
import os
import sqlite3
from flask import Flask, jsonify, request, Response, send_file, render_template, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.routing import BaseConverter

# Custom converter for to_int
class IntConverter(BaseConverter):
    def to_python(self, value):
        try:
            return int(value)
        except (ValueError, TypeError):
            return None

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_FILENAME = 'train_scheduler.db'
DB_PATH = os.path.join(BASE_DIR, DB_FILENAME)
DB_URI = f"sqlite:///{DB_PATH}"

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = DB_URI
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Register custom converter
app.url_map.converters['to_int'] = IntConverter

db = SQLAlchemy(app)

# Helper function for converting to int with default
def to_int(value, default=None):
    try:
        return int(value) if value is not None and value != '' else default
    except (ValueError, TypeError):
        return default

# --- Models (explicit tablenames to avoid ambiguity) ---
class Train(db.Model):
    __tablename__ = 'train'   # matches older default 'train' if it exists
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    type = db.Column(db.String(50))        # express/local/freight
    priority = db.Column(db.Integer, default=1)
    route = db.Column(db.String(100))
    # We declare status here so SQLAlchemy maps it;
    # if the actual DB is missing the column we add it on startup.
    status = db.Column(db.String(30), default='on time')
    arrival_time = db.Column(db.String(20))  
    departure_time = db.Column(db.String(20)) 
    platform = db.Column(db.Integer)


class Station(db.Model):
    __tablename__ = 'station'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))


# --- Helper: ensure DB file & schema is up-to-date ---
def ensure_db_and_columns():
    """Create DB/tables if missing, and add 'status' column to train table if needed."""
    # 1) Ensure DB file directory exists
    # (DB_PATH is in project folder so usually exists)

    # 2) Use SQLAlchemy to create missing tables
    db.create_all()

    # 3) Check whether 'status' column exists in the 'train' table, and add if missing
    if os.path.exists(DB_PATH):
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        # Check if 'train' table exists
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='train'")
        if cur.fetchone():
            cur.execute("PRAGMA table_info('train')")
            cols = [r[1] for r in cur.fetchall()]  # r[1] is column name
            if 'status' not in cols:
                print("[app.py] Adding missing column 'status' to table 'train' ...")
                cur.execute("ALTER TABLE train ADD COLUMN status TEXT DEFAULT 'on time'")
                conn.commit()
        else:
            # If table 'train' doesn't exist, it will be created by db.create_all() above
            pass
        conn.close()


def seed_if_empty():
    """Insert sample trains if the train table is empty."""
    if Train.query.count() == 0:
        print("[app.py] Seeding sample trains ...")
        t1 = Train(name="Express 201", type="express", priority=3, route="A-B", status="on time")
        t2 = Train(name="Freight 301", type="freight", priority=2, route="A-C", status="on time")
        t3 = Train(name="Local 101", type="local", priority=1, route="A-B", status="on time")
        db.session.add_all([t1, t2, t3])
        db.session.commit()
        print("[app.py] Seed complete.")


# ----------------------------
# Conflict Detection Function
# ----------------------------
def check_conflicts(train):
    # Skip conflict detection if platform is not set
    if train.platform is None:
        return []
        
    # Get all trains on the same platform excluding current train
    conflicts = Train.query.filter(
        Train.platform == train.platform,
        Train.id != train.id
    ).all()

    overlapping = []
    for t in conflicts:
        # Skip if any time is missing
        if not all([train.arrival_time, train.departure_time, t.arrival_time, t.departure_time]):
            continue
            
        # Convert time strings to comparable format (assuming HH:MM format)
        def parse_time(time_str):
            parts = time_str.split(':')
            if len(parts) != 2:
                return 0
            try:
                return int(parts[0]) * 60 + int(parts[1])
            except (ValueError, TypeError):
                return 0
            
        train_arrival = parse_time(train.arrival_time)
        train_departure = parse_time(train.departure_time)
        t_arrival = parse_time(t.arrival_time)
        t_departure = parse_time(t.departure_time)
        
        # Check for time overlap
        if not (train_departure <= t_arrival or train_arrival >= t_departure):
            overlapping.append(t)
            
    return overlapping


# --- Routes ---
@app.route('/')
def home():
    return "🚆 Train Scheduler Prototype Running ✅"


@app.route('/schedule')
def schedule():
    trains = Train.query.order_by(Train.id).all()
    result = [{
        "id": t.id,
        "name": t.name,
        "type": t.type,
        "priority": t.priority,
        "route": t.route,
        "status": t.status
    } for t in trains]
    return jsonify(result)


@app.route('/precedence')
def precedence():
    trains = Train.query.all()
    # Sort by priority (descending), then by id (ascending)
    sorted_trains = sorted(trains, key=lambda t: (- (t.priority or 0), t.id or 0))
    result = [{
        "id": t.id,
        "name": t.name,
        "type": t.type,
        "priority": t.priority,
        "route": t.route,
        "status": t.status
    } for t in sorted_trains]
    return jsonify(result)


@app.route('/update_status/<to_int:train_id>/<string:new_status>', methods=['GET', 'POST'])
def update_status(train_id, new_status):
    try:
        t = Train.query.get(train_id)
        if not t:
            return jsonify({"error": "Train not found"}), 404
        t.status = new_status
        db.session.commit()
        return jsonify({"message": f"Train {t.name} status updated to {new_status}"})
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


@app.route('/download_schedule')
def download_schedule():
    trains = Train.query.order_by(Train.id).all()
    data = [{
        "id": t.id,
        "name": t.name,
        "type": t.type,
        "priority": t.priority,
        "route": t.route,
        "status": t.status
    } for t in trains]
    import json
    payload = json.dumps(data, indent=2)
    resp = Response(payload, mimetype='application/json')
    resp.headers['Content-Disposition'] = 'attachment; filename=schedule.json'
    return resp


@app.route('/debug/db_info')
def debug_db_info():
    """Return DB path and list .db files in project folder (helpful for debugging)."""
    files = [f for f in os.listdir(BASE_DIR) if f.endswith('.db')]
    return jsonify({"DB_PATH": DB_PATH, "db_files_in_project": files})

@app.route('/dashboard')
def dashboard():
    trains = Train.query.all()
    
    # Check for conflicts for each train
    conflicts_by_train = {}
    for train in trains:
        conflicts = check_conflicts(train)
        conflicts_by_train[train.id] = conflicts
    
    return render_template('dashboard.html', trains=trains, conflicts_by_train=conflicts_by_train)

@app.route('/update_status_ui/<to_int:train_id>/<string:new_status>')
def update_status_ui(train_id, new_status):
    try:
        train = Train.query.get(train_id)
        if train:
            train.status = new_status
            db.session.commit()
        return redirect(url_for('dashboard'))
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

@app.route('/add_train', methods=['POST'])
def add_train():
    try:
        # Basic validation
        required_fields = ['name', 'type', 'priority', 'route']
        for field in required_fields:
            if not request.form.get(field):
                return jsonify({"error": f"Missing required field: {field}"}), 400
        
        # Get form data
        name = request.form.get('name')
        type_ = request.form.get('type')
        priority = to_int(request.form.get('priority'), 1)
        route = request.form.get('route')
        arrival_time = request.form.get('arrival_time', '')
        departure_time = request.form.get('departure_time', '')
        platform = to_int(request.form.get('platform'), 0)

        new_train = Train(
            name=name, type=type_, priority=priority, route=route,
            status="on time", arrival_time=arrival_time, departure_time=departure_time,
            platform=platform
        )
        db.session.add(new_train)
        db.session.commit()

        # Conflict detection
        conflicts = check_conflicts(new_train)
        if conflicts:
            print("⚠️ Conflict detected with:", [t.name for t in conflicts])

        return redirect(url_for('dashboard'))
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

@app.route('/delete_train/<to_int:train_id>')
def delete_train(train_id):
    try:
        train = Train.query.get(train_id)
        if train:
            db.session.delete(train)
            db.session.commit()
        return redirect(url_for('dashboard'))
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500

@app.route('/edit_train/<to_int:train_id>', methods=['GET', 'POST'])
def edit_train(train_id):
    try:
        train = Train.query.get(train_id)
        if not train:
            return redirect(url_for('dashboard'))

        if request.method == 'POST':
            # Basic validation
            required_fields = ['name', 'type', 'priority', 'route']
            for field in required_fields:
                if not request.form.get(field):
                    return jsonify({"error": f"Missing required field: {field}"}), 400
            
            train.name = request.form.get('name')
            train.type = request.form.get('type')
            train.priority = to_int(request.form.get('priority'), 1)
            train.route = request.form.get('route')
            train.arrival_time = request.form.get('arrival_time', '')
            train.departure_time = request.form.get('departure_time', '')
            train.platform = to_int(request.form.get('platform'), 0)
            db.session.commit()

            conflicts = check_conflicts(train)
            if conflicts:
                print("⚠️ Conflict detected with:", [t.name for t in conflicts])

            return redirect(url_for('dashboard'))

        return render_template('edit_train.html', train=train)
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": str(e)}), 500


# --- Start-up: ensure DB + columns + seed ---
if __name__ == '__main__':
    with app.app_context():
        ensure_db_and_columns()
        seed_if_empty()
    print(f"[app.py] Using DB at: {DB_PATH}")
    app.run(debug=True, port=5000)
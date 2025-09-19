# app.py (replace your current file with this)
import os
import sqlite3
import time
from flask import Flask, jsonify, request, Response,send_file, render_template, redirect, url_for
from flask_sqlalchemy import SQLAlchemy

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_FILENAME = 'train_scheduler.db'
DB_PATH = os.path.join(BASE_DIR, DB_FILENAME)
DB_URI = f"sqlite:///{DB_PATH}"

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = DB_URI
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)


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
def to_int(value, default=None):
    try:
        return int(value) if value is not None and value != '' else default
    except (ValueError, TypeError):
        return default
    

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
    t = Train.query.get(train_id)
    if not t:
        return jsonify({"error": "Train not found"}), 404
    t.status = new_status
    db.session.commit()
    return jsonify({"message": f"Train {t.name} status updated to {new_status}"})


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
    return render_template('dashboard.html', trains=trains)

@app.route('/update_status_ui/<to_int:train_id>/<string:new_status>')
def update_status_ui(train_id, new_status):
    train = Train.query.get(train_id)
    if train:
        train.status = new_status
        db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/add_train', methods=['POST'])
def add_train():
    # Get form data
    name = request.form.get('name')
    type_ = request.form.get('type')
    priority = int(request.form.get('priority'))
    route = request.form.get('route')
    arrival_time = request.form.get('arrival_time')
    departure_time = request.form.get('departure_time')
    platform = int(request.form.get('platform'))

    new_train = Train(
        name=name, type=type_, priority=priority, route=route,
        status="on time", arrival_time=arrival_time, departure_time=departure_time,
        platform=platform
    )
    db.session.add(new_train)
    db.session.commit()

    # Step 9: Conflict detection
    conflicts = check_conflicts(new_train)
    if conflicts:
        print("⚠️ Conflict detected with:", [t.name for t in conflicts])

    return redirect(url_for('dashboard'))


@app.route('/delete_train/<to_int:train_id>')
def delete_train(train_id):
    train = Train.query.get(train_id)
    if train:
        db.session.delete(train)
        db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/edit_train/<to_int:train_id>', methods=['GET', 'POST'])
def edit_train(train_id):
    train = Train.query.get(train_id)
    if not train:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        train.name = request.form.get('name')
        train.type = request.form.get('type')
        train.priority = int(request.form.get('priority'))
        train.route = request.form.get('route')
        train.arrival_time = request.form.get('arrival_time')
        train.departure_time = request.form.get('departure_time')
        train.platform = int(request.form.get('platform'))
        db.session.commit()

        conflicts = check_conflicts(train)
        if conflicts:
            print("⚠️ Conflict detected with:", [t.name for t in conflicts])

        return redirect(url_for('dashboard'))

    return render_template('edit_train.html', train=train)


# ----------------------------
# Step 9: Conflict Detection Function
# ----------------------------
def check_conflicts(train):
    conflicts = Train.query.filter(
        Train.platform == train.platform,
        Train.id != train.id
    ).all()

    overlapping = []
    for t in conflicts:
        # Simple time overlap check assuming format HH:MM
        if not (train.departure_time <= t.arrival_time or train.arrival_time >= t.departure_time):
            overlapping.append(t)
    return overlapping



# --- Start-up: ensure DB + columns + seed ---
if __name__ == '__main__':
    with app.app_context():
        ensure_db_and_columns()
        seed_if_empty()
    print(f"[app.py] Using DB at: {DB_PATH}")
    app.run(debug=True, port=5000)

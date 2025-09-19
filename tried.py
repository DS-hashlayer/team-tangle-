# app.py
import os
import sqlite3
from flask import Flask, jsonify, send_file, render_template, redirect, url_for, request
from flask_sqlalchemy import SQLAlchemy

# ----------------------------
# Database Setup
# ----------------------------
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_FILENAME = 'train_scheduler.db'
DB_PATH = os.path.join(BASE_DIR, DB_FILENAME)
DB_URI = f"sqlite:///{DB_PATH}"

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = DB_URI
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# ----------------------------
# Train Model
# ----------------------------
class Train(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    type = db.Column(db.String(50), nullable=False)
    priority = db.Column(db.Integer, default=1)
    route = db.Column(db.String(200), nullable=False)
    status = db.Column(db.String(50), default="on time")

    #  Scheduling fields
    arrival_time = db.Column(db.String(20))  # e.g., "10:30"
    departure_time = db.Column(db.String(20))  # e.g., "10:45"
    platform = db.Column(db.Integer)

# ----------------------------
# Database Initialization
# ----------------------------
if not os.path.exists(DB_PATH):
    db.create_all()

# ----------------------------
# API Endpoints
# ----------------------------
@app.route('/schedule')
def get_schedule():
    trains = Train.query.all()
    result = []
    for t in trains:
        result.append({
            'id': t.id,
            'name': t.name,
            'type': t.type,
            'priority': t.priority,
            'route': t.route,
            'status': t.status,
            'arrival_time': t.arrival_time,
            'departure_time': t.departure_time,
            'platform': t.platform
        })
    return jsonify(result)

@app.route('/precedence')
def train_precedence():
    trains = Train.query.order_by(Train.priority.desc()).all()
    result = [{'id': t.id, 'name': t.name, 'priority': t.priority} for t in trains]
    return jsonify(result)

@app.route('/update_status/<int:train_id>/<string:new_status>')
def update_status(train_id, new_status):
    train = Train.query.get(train_id)
    if train:
        train.status = new_status
        db.session.commit()
    return jsonify({'success': True})

@app.route('/download_schedule')
def download_schedule():
    import json
    trains = Train.query.all()
    schedule = []
    for t in trains:
        schedule.append({
            'id': t.id,
            'name': t.name,
            'type': t.type,
            'priority': t.priority,
            'route': t.route,
            'status': t.status,
            'arrival_time': t.arrival_time,
            'departure_time': t.departure_time,
            'platform': t.platform
        })
    path = os.path.join(BASE_DIR, 'schedule.json')
    with open(path, 'w') as f:
        json.dump(schedule, f, indent=4)
    return send_file(path, as_attachment=True)

# ----------------------------
# Dashboard Routes (Frontend)
# ----------------------------
@app.route('/dashboard')
def dashboard():
    trains = Train.query.all()
    return render_template('dashboard.html', trains=trains)

@app.route('/update_status_ui/<int:train_id>/<string:new_status>')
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

@app.route('/edit_train/<int:train_id>', methods=['GET', 'POST'])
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

@app.route('/delete_train/<int:train_id>')
def delete_train(train_id):
    train = Train.query.get(train_id)
    if train:
        db.session.delete(train)
        db.session.commit()
    return redirect(url_for('dashboard'))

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

# ----------------------------
# Run App
# ----------------------------
if __name__ == '__main__':
    app.run(debug=True)

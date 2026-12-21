import os
import json
import uuid
import sqlite3
from datetime import datetime
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash

try:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:
    boto3 = None
    BotoCoreError = ClientError = Exception

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "movie_magic.db"))

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-before-production-" + uuid.uuid4().hex)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

# Demo catalogue. Replace with a DynamoDB-backed catalogue or admin workflow as needed.
MOVIES = [
    {"id": "m1", "title": "The Last Horizon", "genre": "Sci-Fi • Adventure", "duration": "2h 08m", "rating": "U/A 13+", "price": 220, "tag": "Now showing", "emoji": "🚀", "description": "A breathtaking journey beyond the edge of the known universe."},
    {"id": "m2", "title": "Midnight in Mumbai", "genre": "Thriller • Mystery", "duration": "2h 02m", "rating": "U/A 16+", "price": 190, "tag": "Trending", "emoji": "🌃", "description": "One city. One night. A secret that changes everything."},
    {"id": "m3", "title": "The Laughing Club", "genre": "Comedy • Family", "duration": "1h 48m", "rating": "U", "price": 180, "tag": "Family pick", "emoji": "😂", "description": "A feel-good comedy about friendship, family and second chances."},
    {"id": "m4", "title": "Kingdom of Ashes", "genre": "Action • Drama", "duration": "2h 21m", "rating": "U/A 13+", "price": 250, "tag": "New release", "emoji": "⚔️", "description": "An unlikely hero rises to protect a kingdom on the brink."},
]

def db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, items_json TEXT NOT NULL,
            total REAL NOT NULL, customer_name TEXT NOT NULL, email TEXT NOT NULL,
            show_date TEXT NOT NULL, show_time TEXT NOT NULL, seats INTEGER NOT NULL,
            status TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id))""")

def dynamodb_table():
    """Optional DynamoDB target. Uses the EC2 instance role; no access keys in code."""
    if not boto3 or not os.environ.get("DYNAMODB_ORDERS_TABLE"):
        return None
    region = os.environ.get("AWS_REGION", "ap-southeast-2")
    return boto3.resource("dynamodb", region_name=region).Table(os.environ["DYNAMODB_ORDERS_TABLE"])

def send_order_notification(order):
    """Optional SNS notification. Configure SNS_TOPIC_ARN and an EC2 IAM role."""
    topic_arn = os.environ.get("SNS_TOPIC_ARN")
    if not topic_arn or not boto3:
        return
    try:
        boto3.client("sns", region_name=os.environ.get("AWS_REGION", "ap-southeast-2")).publish(
            TopicArn=topic_arn,
            Subject=f"Movie Magic order {order['id']}",
            Message=json.dumps(order, ensure_ascii=False, indent=2)
        )
    except (BotoCoreError, ClientError) as exc:
        app.logger.warning("SNS notification failed: %s", exc)

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "info")
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped

def current_user():
    if not session.get("user_id"):
        return None
    with db() as con:
        return con.execute("SELECT id, name, email FROM users WHERE id=?", (session["user_id"],)).fetchone()

@app.context_processor
def inject_globals():
    return {"current_user": current_user(), "cart_count": sum(int(v) for v in session.get("cart", {}).values())}

@app.route("/")
def index():
    return render_template("index.html", movies=MOVIES)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 8:
            flash("Enter your name, a valid email and a password of at least 8 characters.", "error")
            return render_template("register.html")
        try:
            with db() as con:
                cur = con.execute("INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
                                  (name, email, generate_password_hash(password), datetime.utcnow().isoformat()))
                session.clear()
                session["user_id"] = cur.lastrowid
                session["cart"] = {}
            flash("Your account is ready. Welcome to Movie Magic!", "success")
            return redirect(url_for("index"))
        except sqlite3.IntegrityError:
            flash("An account with that email already exists.", "error")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["cart"] = {}
            flash("You are now logged in.", "success")
            return redirect(request.args.get("next") or url_for("index"))
        flash("Incorrect email or password.", "error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))

@app.route("/cart")
def cart():
    cart_data = session.get("cart", {})
    lines, total = [], 0
    for movie in MOVIES:
        qty = int(cart_data.get(movie["id"], 0))
        if qty:
            lines.append({"movie": movie, "qty": qty, "subtotal": qty * movie["price"]})
            total += qty * movie["price"]
    return render_template("cart.html", lines=lines, total=total)

@app.route("/cart/add/<movie_id>", methods=["POST"])
def add_to_cart(movie_id):
    movie = next((m for m in MOVIES if m["id"] == movie_id), None)
    if not movie:
        abort(404)
    qty = max(1, min(int(request.form.get("qty", 1)), 10))
    cart_data = session.get("cart", {})
    cart_data[movie_id] = min(10, int(cart_data.get(movie_id, 0)) + qty)
    session["cart"] = cart_data
    flash(f"{movie['title']} added to your cart.", "success")
    return redirect(url_for("index"))

@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart_data = {}
    for movie in MOVIES:
        try:
            qty = max(0, min(10, int(request.form.get(movie["id"], 0))))
        except ValueError:
            qty = 0
        if qty:
            cart_data[movie["id"]] = qty
    session["cart"] = cart_data
    flash("Cart updated.", "success")
    return redirect(url_for("cart"))

@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    cart_data = session.get("cart", {})
    selected = [(m, int(cart_data.get(m["id"], 0))) for m in MOVIES if int(cart_data.get(m["id"], 0)) > 0]
    if not selected:
        flash("Your cart is empty. Choose a movie first.", "info")
        return redirect(url_for("index"))
    total = sum(m["price"] * q for m, q in selected)
    user = current_user()
    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip()
        show_date = request.form.get("show_date", "")
        show_time = request.form.get("show_time", "")
        seats = sum(q for _, q in selected)
        if not customer_name or not show_date or not show_time:
            flash("Please complete all checkout details.", "error")
            return render_template("checkout.html", selected=selected, total=total, user=user)
        order_id = "MM-" + uuid.uuid4().hex[:10].upper()
        order = {
            "id": order_id, "user_id": int(user["id"]),
            "items": [{"movie_id": m["id"], "title": m["title"], "quantity": q, "unit_price": m["price"]} for m, q in selected],
            "total": total, "customer_name": customer_name, "email": user["email"],
            "show_date": show_date, "show_time": show_time, "seats": seats,
            "status": "Confirmed", "created_at": datetime.utcnow().isoformat()
        }
        with db() as con:
            con.execute("""INSERT INTO orders(id,user_id,items_json,total,customer_name,email,show_date,show_time,seats,status,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (order_id, user["id"], json.dumps(order["items"]), total, customer_name, user["email"],
                 show_date, show_time, seats, "Confirmed", order["created_at"]))
        try:
            table = dynamodb_table()
            if table:
                table.put_item(Item={**order, "items": json.dumps(order["items"])})
        except Exception as exc:
            app.logger.warning("DynamoDB write failed; local order is saved: %s", exc)
        send_order_notification(order)
        session["cart"] = {}
        flash("Booking confirmed! Your order is ready.", "success")
        return redirect(url_for("order_detail", order_id=order_id))
    return render_template("checkout.html", selected=selected, total=total, user=user)

@app.route("/orders")
@login_required
def orders():
    with db() as con:
        rows = con.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC", (session["user_id"],)).fetchall()
    return render_template("orders.html", orders=rows)

@app.route("/orders/<order_id>")
@login_required
def order_detail(order_id):
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, session["user_id"])).fetchone()
    if not order:
        abort(404)
    return render_template("order_detail.html", order=order, items=json.loads(order["items_json"]))

@app.errorhandler(404)
def not_found(_):
    return render_template("not_found.html"), 404

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG") == "1")

# Movie Magic — Smart Movie Ticket Booking System

A responsive Flask movie-ticket booking demo. Backend routes and AWS integration hooks are kept in **one file: `app.py`**. All page styling is embedded in each HTML template using internal `<style>` tags; frontend interactions use small inline JavaScript snippets.

## Features
- Registration, login, logout; Werkzeug password hashing
- Movie listing, session-based cart, cart quantity updates
- Checkout with show date/time and booking confirmation
- User-specific booking history and order detail page
- SQLite for local development
- Optional DynamoDB order write and SNS booking notification using the EC2 instance IAM role
- Mobile-friendly layout; no external CSS or JavaScript libraries

## Run locally
Python 3.10+ recommended.

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

Set a stable secret before running:
```bash
# Linux/macOS
export FLASK_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
# PowerShell
$env:FLASK_SECRET_KEY = "replace-with-a-long-random-secret"
```

Start:
```bash
python app.py
```
Open http://127.0.0.1:5000

The SQLite database is created automatically on first run. The app is a demo booking flow; it does **not** charge a payment card or allocate live cinema seats.

## AWS preparation (EC2 + IAM + DynamoDB + SNS)
1. Launch an EC2 instance (Amazon Linux 2023 or Ubuntu) and install Python 3.10+, pip and Git.
2. Attach an EC2 IAM role (instance profile) — do not put AWS access keys in source code.
3. Grant the role only the permissions needed:
   - DynamoDB: `dynamodb:PutItem` on the specific orders table.
   - SNS: `sns:Publish` on the specific topic.
4. Create a DynamoDB table with partition key `id` (String). Set environment variables:
```bash
export AWS_REGION=ap-southeast-2
export DYNAMODB_ORDERS_TABLE=MovieMagicOrders
export SNS_TOPIC_ARN=arn:aws:sns:ap-southeast-2:ACCOUNT_ID:MovieMagicBookings
```
5. Install dependencies and run behind Gunicorn + Nginx. Example:
```bash
pip install gunicorn
gunicorn --bind 127.0.0.1:8000 --workers 2 --threads 4 --timeout 120 app:app
```
6. For production, set a strong persistent `FLASK_SECRET_KEY`, use HTTPS, configure secure cookies behind HTTPS (`SESSION_COOKIE_SECURE=True`), add CSRF protection, rate limiting, input validation, backups, monitoring and a real payment provider before accepting payments.

### Important AWS notes
- The app uses the EC2 instance role via boto3's default credential chain.
- SQLite is suitable for a single-instance demo, not a robust multi-instance production database. Move users and orders to DynamoDB/RDS before scaling horizontally.
- If DynamoDB/SNS environment variables are absent, the app runs locally without AWS.
- SNS notification failures and DynamoDB write failures are logged; the local SQLite order remains saved.

## Project structure
```text
movie_magic/
├── app.py
├── requirements.txt
├── README.md
└── templates/
    ├── index.html
    ├── register.html
    ├── login.html
    ├── cart.html
    ├── checkout.html
    ├── orders.html
    ├── order_detail.html
    └── not_found.html
```

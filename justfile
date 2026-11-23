export HOST_UID := `id -u`
export HOST_GID := `id -g`

# List the commands
default:
    @just --list

# Build the app and serve the chat, reading the Snowflake Gold layer in .env
start:
    docker compose up --build app

# Stop everything, the checker's Postgres copy too; it keeps its data
stop:
    docker compose --profile checker down

# Score a day's check questions, with the app running: `just check 3`, or `just check all`
check day="1":
    docker compose --profile checker up -d --wait warehouse
    docker compose --profile checker run --rm seed
    docker compose exec app python -m checks.run --day {{day}}

# Ask one question from the command line, through the same run_agent as the chat
ask question:
    docker compose exec -T app python -m agent.run_agent "{{question}}"

# Add loyalty customers to the database in WAREHOUSE_ADMIN_URL
customers:
    docker compose --profile checker run --rm -e WAREHOUSE_ADMIN_URL app python db/add_customers.py

# Make a local environment, so your editor knows the packages
install:
    uv sync

# The eval set: fixed questions with known answers, on Snowflake (about $0.40 a run)
evals:
    docker compose exec app python -m evals.run

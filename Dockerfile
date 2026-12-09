FROM python:3.12-alpine

WORKDIR /app

COPY requirements.txt .

RUN pip install -r requirements.txt

COPY . .

EXPOSE 5001

# demo_run.py = run.py plus the fake demo users, so a reviewer can try the app right away.
# Use run.py here for an instance without demo accounts.
CMD ["python", "demo_run.py"]

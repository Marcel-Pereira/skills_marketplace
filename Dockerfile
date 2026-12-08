FROM python:3.12-alpine

WORKDIR /app

COPY requirements.txt .

RUN pip install -r requirements.txt

COPY . .

EXPOSE 5001

# Load the skill catalog and the demo accounts, then start the app. Both commands skip
# anything that is already there, so restarting the container is safe.
CMD ["sh", "-c", "python -m flask --app app seed-demo && python run.py"]

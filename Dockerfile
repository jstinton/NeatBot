FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py group_trip.py referrals.py bears.py holiday_posts.py easter_eggs.py bar_games.py last_pour.py midnight_mode.py auto_reactions.py allocation_seasons.py bottles.json ./
COPY assets ./assets

CMD ["python", "bot.py"]

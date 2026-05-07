FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir -e .

COPY . .

ENV DATABASE_URL=sqlite:///./data.sqlite
ENV SECRET_KEY=""
ENV EMAIL_PEPPER=""

CMD ["python", "run.py"]

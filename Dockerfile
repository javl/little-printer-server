FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir -e .

COPY . .

ENV DATABASE_URL=sqlite:///./data.sqlite
ENV SECRET_KEY=""
ENV EMAIL_PEPPER=""

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "5000"]

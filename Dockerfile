FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir -e .

COPY . .

ARG GIT_BRANCH=""
ENV GIT_BRANCH=${GIT_BRANCH}
ENV DATABASE_URL=sqlite:///./data.sqlite
ENV SECRET_KEY=""

COPY entrypoint.sh .
RUN chmod +x entrypoint.sh
CMD ["./entrypoint.sh"]

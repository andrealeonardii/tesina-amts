FROM python:3.12-slim
WORKDIR /workspace
COPY dashboard/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python", "-m", "gunicorn", "--chdir", "/workspace/dev", "--bind", "0.0.0.0:8000", "dashboard:application"]

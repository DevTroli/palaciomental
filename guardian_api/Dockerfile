FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY guardian_api/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && useradd --uid 10001 --create-home guardian
COPY --chown=guardian:guardian guardian_api /app/guardian_api
USER guardian
EXPOSE 8080
ENTRYPOINT ["python", "-m", "guardian_api"]
CMD ["api"]

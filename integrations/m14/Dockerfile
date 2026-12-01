FROM python:3.12-slim
WORKDIR /app
COPY integrations/m14/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home m14
COPY utils/todo_db.py utils/todo_chat.py utils/github_backup_sync.py \
     utils/github_cli.py utils/todo_backup_validation.py utils/data_sync_validation.py \
     utils/m14_events.py utils/m14_caldav.py utils/m14_calendar_sync.py /app/utils/
COPY scripts/m14_mcp.py scripts/m14_calendar_sync.py /app/scripts/
RUN mkdir -p /var/lib/m14-auth /var/lib/m14-calendar && chown m14:m14 /var/lib/m14-auth /var/lib/m14-calendar
USER m14
ENV M14_AUTH_STATE_DIR=/var/lib/m14-auth
ENV M14_CALDAV_STATE_FILE=/var/lib/m14-calendar/state.json
EXPOSE 8000
CMD ["python", "scripts/m14_mcp.py", "--transport", "http"]

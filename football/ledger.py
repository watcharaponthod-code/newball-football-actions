"""Durable channel publication receipts stored on the default branch."""
import base64
import datetime as dt
import json
import os
import re
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO = 'watcharaponthod-code/newball-football-actions'
URL = f'https://api.github.com/repos/{REPO}/contents/football/published.json'


def github(url, payload=None):
    headers = {'Authorization': 'Bearer ' + os.environ['NEWBALL_LEDGER_TOKEN'],
               'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'}
    data = json.dumps(payload).encode() if payload else None
    request = Request(url, headers=headers, data=data, method='PUT' if payload else 'GET')
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def load():
    record = github(URL + '?ref=main')
    entries = json.loads(base64.b64decode(record['content']))
    if not isinstance(entries, list):
        raise ValueError('Publication receipts must be a list')
    return record['sha'], entries


def update(topic, video=None):
    if video and not re.fullmatch(r'[\w-]{11}', video):
        raise ValueError('Invalid YouTube receipt')
    run = os.environ['GITHUB_RUN_ID']
    for attempt in range(4):
        sha, entries = load()
        if video:
            owned = next((entry for entry in entries if entry['topic'] == topic and entry.get('run') == run), None)
            if owned is None:
                raise RuntimeError('The upload has no matching reservation')
            owned['video'] = video
        else:
            if any(entry['topic'] == topic for entry in entries):
                return False
            entries.append({'topic': topic, 'run': run, 'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'video': None})
        data = {'message': 'Newball: record an upload receipt' if video else 'Newball: reserve a news story',
                'content': base64.b64encode((json.dumps(entries, indent=2) + '\n').encode()).decode(),
                'sha': sha, 'branch': 'main'}
        try:
            github(URL, data)
            return True
        except HTTPError as error:
            if error.code not in (409, 422) or attempt == 3:
                raise
            time.sleep(1)
    raise RuntimeError('Could not update the publication receipts')


def combine(entries, youtube, today, tz):
    records = dict(youtube)
    known = {topic for topic, _ in youtube.values()}
    for entry in entries:
        vid = entry.get('video')
        if vid or entry['topic'] not in known:
            stamp = dt.datetime.fromisoformat(entry['at'].replace('Z', '+00:00'))
            records.setdefault(vid or ('pending:' + entry['topic']), (entry['topic'], stamp))
    return {topic for topic, _ in records.values()}, sum(stamp.astimezone(tz).date() == today for _, stamp in records.values())

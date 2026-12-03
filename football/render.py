import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid

from fixtures import candidates
import ledger
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

CHANNEL = 'UCrR_SfvAqhr940W0udsyeDg'
VIDEO_API = 'https://gateway.maton.ai/youtube/'
TOPIC_MARKER = 'Newball Football: '
THAI_ZONE = dt.timezone(dt.timedelta(hours=7))
DAILY_LIMIT = 15
MUSIC_URL = 'https://incompetech.com/music/royalty-free/mp3-royaltyfree/News%20Theme.mp3'
MUSIC_SHA256 = '671e9432ce2361a0074a5c97a9d2e19e495f8ff29e6cbad2afe35e2a7d6057e4'
MUSIC = ('Music: News Theme by Kevin MacLeod (Incompetech). '
         'https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1100544\n'
         'CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ — looped, faded and mixed under narration.')
ROOT = Path(__file__).resolve().parent

def request(url, *, data=None, headers=None, limit=4_000_000, timeout=45, response_headers=None):
    try:
        with urlopen(Request(url, data=data, headers=headers or {}), timeout=timeout) as response:
            if response_headers is not None:
                response_headers.update(response.headers.items())
            body = response.read(limit + 1)
            if len(body) > limit:
                raise RuntimeError('Response exceeds size limit')
            return body
    except HTTPError as error:
        raise RuntimeError(f'{urlsplit(url).hostname} returned HTTP {error.code}') from None


class Media:
    def __init__(self, directory):
        self.process = subprocess.Popen([sys.executable, str(ROOT / 'media_mcp.py'), str(directory)],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8',
                                        env={'SYSTEMROOT': os.environ['SYSTEMROOT']} if 'SYSTEMROOT' in os.environ else {})
        self.number = 0

    def __enter__(self):
        self.call('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                 'clientInfo': {'name': 'vdstudio-render', 'version': '1'}})
        self.process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.process.stdin.flush()
        return self

    def __exit__(self, *_exception):
        self.process.stdin.close()
        self.process.wait(timeout=10)

    def call(self, method, params):
        self.number += 1
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.number, 'method': method, 'params': params}) + '\n')
        self.process.stdin.flush()
        response = json.loads(self.process.stdout.readline())
        if response['id'] != self.number or response['result'].get('isError'):
            raise RuntimeError(f'MCP request failed: {method}, {params.get("name", "")}, {params.get("arguments", {})}')
        return response['result']

    def tool(self, name, arguments=None):
        result = self.call('tools/call', {'name': name, 'arguments': arguments or {}})
        return json.loads(result['content'][0]['text'])


def youtube(route, query, data=None, content_type=None, response_headers=None):
    headers = {'Authorization': 'Bearer ' + os.environ['MATON_API_KEY'],
               'Maton-Connection': os.environ['MATON_NEWBALL_CONNECTION']}
    if content_type:
        headers['Content-Type'] = content_type
    return json.loads(request(VIDEO_API + route + '?' + urlencode(query), data=data, headers=headers, timeout=180,
                              response_headers=response_headers))


def verified_uploads_playlist(response_headers=None):
    result = youtube('youtube/v3/channels', {'part': 'contentDetails', 'mine': 'true'}, response_headers=response_headers)
    if [item['id'] for item in result['items']] != [CHANNEL]:
        raise RuntimeError('Maton connection did not resolve to Newball')
    return result['items'][0]['contentDetails']['relatedPlaylists']['uploads']


def upload(final, topic, title, assets):
    credits = dict.fromkeys(f"{asset['credit']} — {asset['source']} — Rights: {asset['rights_url']}" for asset in assets.values())
    hashtags = topic.get('hashtags', '#Shorts #FootballNews')
    tags = topic.get('tags') or [topic['question'], *(word[1:] for word in hashtags.split() if word.startswith('#'))]
    description = '\n'.join([topic.get('summary', title), '', 'Sources and footage credits',
                             *topic['sources'], '', 'Licensed match highlights:',
                             *credits, MUSIC, '', hashtags,
                             TOPIC_MARKER + topic['id']])
    metadata = {'snippet': {'title': title, 'description': description, 'defaultLanguage': 'en',
                            'defaultAudioLanguage': 'en', 'categoryId': '17', 'tags': tags},
                'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}}
    boundary = uuid.uuid4().hex
    message = (f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(metadata)}\r\n'
               f'--{boundary}\r\nContent-Type: video/mp4\r\n\r\n').encode()
    result = youtube('upload/youtube/v3/videos', {'part': 'snippet,status', 'uploadType': 'multipart'},
                     message + final.read_bytes() + f'\r\n--{boundary}--\r\n'.encode(),
                     'multipart/related; boundary=' + boundary)
    if result.get('snippet', {}).get('channelId') != CHANNEL or not re.fullmatch(r'[\w-]{11}', result.get('id', '')):
        raise RuntimeError('Upload result did not verify Newball and video ID')
    print('Uploaded https://youtube.com/shorts/' + result['id'], flush=True)
    return result['id']


def published_shorts(playlist, today):
    records = {}
    token = None
    while True:
        query = {'part': 'snippet,contentDetails', 'playlistId': playlist, 'maxResults': 50}
        if token:
            query['pageToken'] = token
        page = youtube('youtube/v3/playlistItems', query)
        for record in page['items']:
            lines = record['snippet'].get('description', '').splitlines()
            details = record['contentDetails']
            if lines and lines[-1].startswith(TOPIC_MARKER) and details.get('videoPublishedAt'):
                topic = lines[-1].removeprefix(TOPIC_MARKER).strip()
                date = dt.datetime.fromisoformat(details['videoPublishedAt'].replace('Z', '+00:00'))
                records[details['videoId']] = topic, date
        token = page.get('nextPageToken')
        if not token:
            return ledger.combine(ledger.load()[1], records, today, THAI_ZONE)


def bind_highlights(story, catalog):
    match = story.get('match_key') or story['id']
    rows = [asset for asset in catalog if asset.get('kind') == 'match_highlight'
            and asset.get('match_key') == match and urlsplit(asset.get('rights_url', '')).scheme == 'https'
            and re.fullmatch(r'[a-f\d]{64}', asset.get('sha256', ''))]
    ordered = list(dict.fromkeys(asset['id'] for asset in rows))
    beats = story['beats']
    if len(ordered) < 2 * len(beats):
        return None
    return {**story, 'footage_kind': 'match_highlight',
            'beats': [{**beat, 'shots': ordered[i * 2:i * 2 + 2]} for i, beat in enumerate(beats)]}


def load_story(day, used, require_highlights):
    stories = json.loads((ROOT / 'queue.json').read_text(encoding='utf-8'))
    catalog = json.loads((ROOT / 'footage.json').read_text(encoding='utf-8')) if require_highlights else []
    if require_highlights and not any(asset.get('kind') == 'match_highlight' for asset in catalog):
        return None
    approved = (story for story in stories if story['id'] not in used
                and dt.date.fromisoformat(story['available_from']) <= day < dt.date.fromisoformat(story['expires']))
    for story in approved:
        selected = bind_highlights(story, catalog) if require_highlights else story
        if selected:
            return selected
    manual_previews = {key for story in stories for key in story.get('match_ids', [])}
    new = candidates(dt.datetime.now(dt.timezone.utc), used, manual_previews)
    for story in new:
        if require_highlights and story['id'].endswith('-preview'):
            continue
        selected = bind_highlights(story, catalog) if require_highlights else story
        if selected:
            return selected
    return None


def ff(directory, *args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)],
                   cwd=directory, timeout=150, check=True)


def draw_overlay(path, story, beat):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new('RGBA', (1080, 1920))
    draw = ImageDraw.Draw(image)
    bold = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'

    def text(label, x, y, size, color='#f5fff7', width=840):
        font = ImageFont.truetype(bold, size)
        while size > 24 and draw.textlength(label, font=font) > width:
            size -= 2
            font = ImageFont.truetype(bold, size)
        draw.text((x, y), label, font=font, fill=color)

    draw.rounded_rectangle((75, 150, 946, 470), radius=32, fill=(6, 22, 31, 224))
    draw.rectangle((98, 177, 144, 185), fill='#50f5a6')
    text('NEWBALL', 158, 162, 32, color='#50f5a6')
    text(beat['label'], 100, 225, 52)
    for i, line in enumerate(beat['panel']):
        text(line, 102, 300 + i * 47, 38 if i == 0 else 32)
    draw.rounded_rectangle((83, 515, 495, 565), radius=13, fill=(6, 22, 31, 221))
    label = 'MATCH HIGHLIGHTS' if story.get('footage_kind') == 'match_highlight' else 'ILLUSTRATIVE FOOTBALL FOOTAGE'
    text(label, 103, 527, 21, color='#d5e7df')
    image.save(path)


def subtitles(path, narration, length):
    words = narration.split()
    head = ('[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n'
            '[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n'
            'Style: Caption,DejaVu Sans,56,&H00FFFFFF,&H00FFFFFF,&H00141A11,&H00141A11,-1,0,0,0,100,100,0,0,1,5,2,2,90,150,365,1\n'
            '[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n')
    for start in range(0, len(words), 5):
        end = min(start + 5, len(words))
        left, right = start * length / len(words), end * length / len(words)
        phrase = re.sub(r'[{}\\]', '', ' '.join(words[start:end]))
        head += f'Dialogue: 0,0:00:{left:05.2f},0:00:{right:05.2f},Caption,,0,0,0,,{phrase}\n'
    path.write_text(head, encoding='utf-8')


def make_short(story, directory, assets):
    import soundfile
    from kokoro_onnx import Kokoro

    voice_path = Path(os.environ['NEWBALL_VOICE_DIR'])
    narrator = Kokoro(str(voice_path / 'voice.onnx'), str(voice_path / 'voices.bin'))
    durations = []
    for i, beat in enumerate(story['beats']):
        caption, speech = beat['voice'], beat.get('speech', beat['voice'])
        samples, rate = narrator.create(speech, voice='bm_george', speed=1.04 if i in (0, 2) else 1.00,
                                        lang='en-gb')
        if not samples.size or abs(samples).max() < 0.02:
            raise RuntimeError('Narration was silent')
        duration = len(samples) / rate
        durations.append(duration + 0.18)
        soundfile.write(directory / f'voice{i}.wav', samples, rate, subtype='PCM_16')
        draw_overlay(directory / f'panel{i}.png', story, beat)
        subtitles(directory / f'sub{i}.ass', caption, duration)
        first, second = (assets[key]['path'] for key in beat['shots'])
        length = duration + 0.18
        cut = length * (0.44 if i % 2 == 0 else 0.55)
        frame = ('scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2,'
                 'crop=1080:1920,setsar=1,fps=30')
        composition = (f'[0:v]{frame},trim=duration={cut:.4f},setpts=PTS-STARTPTS[a];'
                       f'[1:v]{frame},trim=duration={length-cut:.4f},setpts=PTS-STARTPTS[b];'
                       '[a][b]concat=n=2:v=1:a=0[footage];'
                       f'[footage][2:v]overlay=shortest=1,ass=sub{i}.ass[v]')
        ff(directory, '-threads', '2', '-stream_loop', '-1', '-i', first, '-threads', '2',
           '-stream_loop', '-1', '-i', second, '-loop', '1', '-framerate', '30', '-i',
           f'panel{i}.png', '-i', f'voice{i}.wav', '-filter_complex_threads', '2',
           '-filter_complex', composition, '-map', '[v]', '-map', '3:a',
           '-af', 'loudnorm=I=-17:TP=-1.5:LRA=11,apad', '-t', f'{length:.3f}',
           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p',
           '-c:a', 'aac', '-ar', '48000', '-ac', '2', f'part{i}.mp4')
        print(f"Cut {i * 2 + 1}–{i * 2 + 2}: {' + '.join(beat['shots'])}", flush=True)
    total = sum(durations)
    if not 25 <= total < 59.5:
        raise RuntimeError(f'Unexpected Shorts running time {total:.2f}s')
    (directory / 'parts.txt').write_text(''.join(f"file 'part{i}.mp4'\n" for i in range(len(durations))))
    track = request(MUSIC_URL, headers={'User-Agent': 'NewballFootballNews/1.0'}, limit=1_000_000, timeout=20)
    if hashlib.sha256(track).hexdigest() != MUSIC_SHA256:
        raise RuntimeError('News music failed its file integrity check')
    (directory / 'news-theme.mp3').write_bytes(track)
    fade_start = total - 1.2
    mix = ('[1:a]volume=-23dB,afade=t=in:d=0.20,'
           f'afade=t=out:st={fade_start:.2f}:d=1.2[theme];'
           '[0:a][theme]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.94[mixed]')
    ff(directory, '-f', 'concat', '-safe', '1', '-i', 'parts.txt',
       '-stream_loop', '-1', '-i', 'news-theme.mp3', '-filter_complex', mix,
       '-map', '0:v:0', '-map', '[mixed]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k',
       '-movflags', '+faststart', 'final.mp4')
    print(f'Verified 1080x1920, {total:.2f}s with {len(assets)} football source clips, narrator and News Theme', flush=True)
    return directory / 'final.mp4'


def main():
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        raise SystemExit('Run production on GitHub Actions')
    mode = os.environ['NEWBALL_MODE']
    if mode not in ('check', 'preview', 'publish'):
        raise SystemExit('Unsupported Newball mode')
    today = dt.datetime.now(THAI_ZONE).date()
    headers = {}
    playlist = verified_uploads_playlist(headers)
    used, count = published_shorts(playlist, today)
    quota = next((v for k, v in headers.items() if k.lower() == 'ratelimit'), '')
    remaining = re.search(r'"maton-daily"[^,]*;r=(\d+)', quota)
    capacity = count < DAILY_LIMIT and bool(remaining and int(remaining[1]) >= 110)
    snapshot = Path('newball-selected-story.json')
    if mode == 'publish' and snapshot.is_file():
        story = json.loads(snapshot.read_text(encoding='utf-8'))
        if story['id'] in used:
            story = None
    else:
        story = load_story(today, used, require_highlights=mode != 'preview') if capacity or mode == 'preview' else None
    if mode != 'preview' and story and story.get('footage_kind') != 'match_highlight':
        story = None
    ready = story is not None and capacity
    if mode == 'check':
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as file:
            file.write(f"ready={'true' if ready else 'false'}\n")
        if ready:
            snapshot.write_text(json.dumps(story), encoding='utf-8')
        if ready:
            print('A news story with licensed match highlights is ready', flush=True)
        elif capacity:
            print('Waiting for licensed highlights of the match; no upload', flush=True)
        else:
            print('Daily upload limit or free Maton allowance reached', flush=True)
        return
    if story is None or (mode == 'publish' and not ready):
        raise SystemExit('No eligible news story to render')
    directory = Path('newball-output').resolve()
    directory.mkdir(exist_ok=True)
    shot_ids = [shot for beat in story['beats'] for shot in beat.get('shots', [])]
    if any(len(beat.get('shots', [])) != 2 for beat in story['beats']) or len(set(shot_ids)) != len(shot_ids):
        raise RuntimeError('Each beat needs two distinct reviewed football clips')
    with Media(directory) as media:
        assets = {key: media.tool('download_footage', {'asset_id': key}) for key in shot_ids}
        final = make_short(story, directory, assets)
    if mode == 'publish':
        verified_uploads_playlist()
        if not ledger.update(story['id']):
            print('Story already has a publication receipt or reservation', flush=True)
            return
        video = upload(final, story, story['title'], assets)
        ledger.update(story['id'], video)



if __name__ == '__main__':
    main()

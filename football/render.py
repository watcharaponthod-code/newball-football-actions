import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

CHANNEL = 'UCrR_SfvAqhr940W0udsyeDg'
VIDEO_API = 'https://gateway.maton.ai/youtube/'
TOPIC_MARKER = 'Newball Football: '
THAI_ZONE = dt.timezone(dt.timedelta(hours=7))
DAILY_LIMIT = 6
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
    credits = dict.fromkeys(f"{asset['credit']} — {asset['source']}" for asset in assets.values())
    hashtags = topic.get('hashtags', '#Shorts #FootballNews')
    tags = topic.get('tags') or [topic['question'], *(word[1:] for word in hashtags.split() if word.startswith('#'))]
    description = '\n'.join([topic.get('summary', title), '', 'Sources and footage credits',
                             *topic['sources'], *credits, MUSIC, '', hashtags, TOPIC_MARKER + topic['id']])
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


def published_shorts(playlist, today):
    used, today_count = {}, 0
    token = None
    while True:
        query = {'part': 'snippet,contentDetails', 'playlistId': playlist, 'maxResults': 50}
        if token:
            query['pageToken'] = token
        page = youtube('youtube/v3/playlistItems', query)
        for record in page['items']:
            lines = record['snippet'].get('description', '').splitlines()
            if not lines or not lines[-1].startswith(TOPIC_MARKER):
                continue
            published = record['contentDetails'].get('videoPublishedAt')
            topic_id = lines[-1].removeprefix(TOPIC_MARKER).strip()
            date = dt.datetime.fromisoformat(published) if published else dt.datetime.min.replace(tzinfo=dt.timezone.utc)
            if topic_id not in used or date > used[topic_id]:
                used[topic_id] = date
            if published and date.astimezone(THAI_ZONE).date() == today:
                today_count += 1
        token = page.get('nextPageToken')
        if not token:
            return used, today_count



def load_story(day, used):
    stories = json.loads((ROOT / 'queue.json').read_text(encoding='utf-8'))
    return next((story for story in stories if story['id'] not in used
                 and dt.date.fromisoformat(story['available_from']) <= day < dt.date.fromisoformat(story['expires'])), None)


def ff(directory, *args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)],
                   cwd=directory, timeout=150, check=True)


def draw_panel(path, story, beat, number):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new('RGB', (1080, 1920), '#071923')
    draw = ImageDraw.Draw(image)
    bold = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
    regular = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'

    def text(label, x, y, size, *, color='#f6faf8', font=bold, width=810):
        face = ImageFont.truetype(font, size)
        while draw.textlength(label, font=face) > width and size > 26:
            size -= 2
            face = ImageFont.truetype(font, size)
        draw.text((x, y), label, font=face, fill=color)

    draw.rectangle((0, 0, 1080, 20), fill='#50f5a6')
    text('NEWBALL', 88, 153, 67)
    text(story['desk'], 90, 260, 34, color='#83a1a0')
    text(beat['label'], 88, 388, 58, color='#50f5a6')
    draw.rounded_rectangle((88, 500, 950, 1120), radius=36, fill='#102f37')
    draw.rounded_rectangle((130, 550, 908, 1050), radius=16, outline='#2b5955', width=4)
    draw.line((520, 550, 520, 1050), fill='#2b5955', width=4)
    draw.ellipse((447, 727, 593, 873), outline='#2b5955', width=4)
    draw.rectangle((130, 670, 249, 930), outline='#2b5955', width=4)
    draw.rectangle((789, 670, 908, 930), outline='#2b5955', width=4)
    draw.rounded_rectangle((154, 644, 884, 958), radius=22, fill='#0a2429')
    for row, line in enumerate(beat['panel']):
        text(line, 199, 680 + row * 88, 53 if row == 0 else 47, width=635)
    draw.rectangle((90, 1200, 915, 1205), fill='#244650')
    draw.rectangle((90, 1200, 90 + 825 * (number + 1) / len(story['beats']), 1205), fill='#50f5a6')
    text(story['source_label'], 90, 1275, 34, color='#8aabaa', font=regular)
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


def make_short(story, directory):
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
        draw_panel(directory / f'panel{i}.png', story, beat, i)
        subtitles(directory / f'sub{i}.ass', caption, duration)
        ff(directory, '-loop', '1', '-framerate', '30', '-i', f'panel{i}.png', '-i', f'voice{i}.wav',
           '-vf', f'ass=sub{i}.ass', '-af', 'loudnorm=I=-17:TP=-1.5:LRA=11,apad',
           '-t', f'{duration+0.18:.3f}', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21',
           '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-ar', '48000', '-ac', '2', f'part{i}.mp4')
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
    print(f'Verified 1080x1920, {total:.2f}s with narrator and News Theme', flush=True)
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
    story = load_story(today, used)
    ready = story is not None and count < DAILY_LIMIT and bool(remaining and int(remaining[1]) >= 110)
    if mode == 'check':
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as file:
            file.write(f"ready={'true' if ready else 'false'}\n")
        print('News story is ready' if ready else 'No eligible news story or free upload allowance')
        return
    if story is None or (mode == 'publish' and not ready):
        raise SystemExit('No eligible news story to render')
    directory = Path('newball-output').resolve()
    directory.mkdir(exist_ok=True)
    final = make_short(story, directory)
    if mode == 'publish':
        verified_uploads_playlist()
        upload(final, story, story['title'], {})


if __name__ == '__main__':
    main()

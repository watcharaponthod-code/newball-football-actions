"""Prepare original football shorts from dated score and fixture facts."""
import concurrent.futures
import datetime as dt
import json
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


ESPN = 'https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard'
THAI = dt.timezone(dt.timedelta(hours=7))
NAMES = {
    '700': 'Premier League',
    '740': 'La Liga',
    '720': 'Bundesliga',
    '730': 'Serie A',
    '710': 'Ligue 1',
    '775': 'Champions League',
}
SHOTS = ('fans', 'night-game', 'training', 'running-match',
         'team-lineup', 'dribble', 'goal-ball', 'stadium')


def scoreboard(day):
    url = ESPN + '?' + urlencode({'dates': day.strftime('%Y%m%d')})
    try:
        with urlopen(Request(url, headers={'User-Agent': 'NewballFootballNews/1.0',
                                            'Accept': 'application/json'}), timeout=10) as response:
            data = response.read(4_000_001)
            if len(data) <= 4_000_000:
                events = json.loads(data).get('events', [])
                return events if isinstance(events, list) else []
    except (OSError, ValueError):
        print(f'Football scoreboard was unavailable for {day}', flush=True)
    return []


def text(value, max_length=70):
    return ' '.join(str(value or '').split())[:max_length]


def match_link(event):
    for link in event.get('links', []):
        url = urlsplit(link.get('href', ''))
        if url.scheme == 'https' and url.netloc in {'www.espn.com', 'www.espn.co.uk'} and url.path.startswith('/soccer/'):
            return url._replace(query='', fragment='').geturl()
    return None


def parse_event(event, now):
    try:
        number = str(event['id'])
        if not re.fullmatch(r'\d{6,14}', number):
            return
        kick = dt.datetime.fromisoformat(event['date'].replace('Z', '+00:00'))
        comp, = event['competitions']
        teams = {team['homeAway']: team for team in comp['competitors']}
        home, away = teams['home'], teams['away']
        names = [text(t['team'].get('displayName')) for t in (home, away)]
        if len(set(names)) != 2 or any(not name or name.casefold() in ('tbd', 'tba', 'winner', 'unknown') for name in names):
            return
        if any(re.search(r'\b(?:TBD|TBA|winner of|loser of)\b', name, flags=re.I) for name in names):
            return
        status = event['status']['type']
        stage = status['name']
        source = match_link(event)
        if not source:
            return
        if stage == 'STATUS_FULL_TIME' and status['completed'] is True and dt.timedelta(hours=1) < now-kick < dt.timedelta(hours=42):
            scores = [int(t['score']) for t in (home, away)]
            if any(score < 0 or score > 30 for score in scores):
                return
            phase = 'result'
        elif stage == 'STATUS_SCHEDULED' and status['state'] == 'pre' and dt.timedelta(minutes=50) < kick-now < dt.timedelta(hours=56):
            scores, phase = None, 'preview'
        else:
            return
    except (KeyError, TypeError, ValueError, OverflowError):
        return
    league_id = re.search(r'~l:(\d+)~', str(event.get('uid', '')))
    league = NAMES.get(league_id[1] if league_id else '', '')
    venue = text((comp.get('venue') or {}).get('fullName'))
    goals = [moment for moment in (comp.get('details') or []) if isinstance(moment, dict)
             and moment.get('scoringPlay') is True and not moment.get('shootout')]
    return number, kick, names, venue, league, scores, goals, phase, source


def make_beats(number, lines):
    offset = int(number) % len(SHOTS)
    order = SHOTS[offset:] + SHOTS[:offset]
    if int(number[-1]) % 2:
        order = order[::-1]
    return [{'label': label, 'panel': panel, 'voice': voice, 'shots': list(order[i * 2:i * 2 + 2])}
            for i, (label, panel, voice) in enumerate(lines)]


def make_story(match):
    number, kick, (home, away), venue, league, scores, goals, phase, source = match
    thai_time = kick.astimezone(THAI)
    game_date = kick.strftime('%d %B').lstrip('0')
    utc_time = kick.strftime('%H:%M UTC')
    fixture = f'{home} vs {away}'
    segment = league.upper() if league else 'WORLD FOOTBALL'
    if phase == 'result':
        first, second = scores
        score = f'{first}-{second}'
        if first == second:
            start = f'Full time, and they share the result. {home} {first}, {away} {second}. Here is the scoreline that goes into the record.'
            summary = f'{home} and {away} finished level at {score}.'
        else:
            winner, loser, winning, losing = (home, away, first, second) if first > second else (away, home, second, first)
            start = f'There is the final whistle. {winner} beat {loser}, {winning} to {losing}. That is the confirmed full-time score.'
            summary = f'{winner} won {winning}-{losing} against {loser}.'
        where = f'The game took place at {venue}. ' if venue else ''
        context = f'{where}The match was played on {game_date} and the match centre now lists it as full time.'
        names = []
        for goal in goals:
            actors = goal.get('athletesInvolved') or []
            player = text(actors[0].get('displayName') if actors and isinstance(actors[0],dict) else '')
            if player and not goal.get('ownGoal') and player not in names:
                names.append(player)
        if names:
            short = names[:2]
            players = ' and '.join(short)
            middle = ('The match centre lists ' + players + (' among the goalscorers.' if len(goals)>len(short)
                                                            else ' on the scoresheet.')
                      + ' The result shown here is the final score.')
            middle_panel = [*short, 'ON THE SCORESHEET']
        else:
            middle = (f'That is {first + second} goal{"s" if first + second != 1 else ""} on the scoreboard. '
                      'Use the linked match centre for the play-by-play and the full match statistics.')
            middle_panel = [f'{first + second} TOTAL GOALS', 'CONFIRMED FULL TIME']
        lines = [
            ('FULL TIME', [home, score, away], start),
            ('RESULT CONFIRMED', [game_date.upper(), (venue or fixture)], context),
            ('MATCH NOTES', middle_panel, middle),
            ('THE FINAL SCORE', [home, score, away], f'One last look at the final score. {home} {first}, {away} {second}. The match source is linked below.'),
        ]
        title = f'{home} {score} {away}: Full-Time Result'
    else:
        summary = f'{home} face {away} on {game_date}. Kickoff is scheduled for {utc_time}.'
        when = f'{kick:%A} the {kick.day} of {kick:%B}'
        local = f"{thai_time:%H:%M}"
        day_note = f' on {thai_time:%A}' if thai_time.date() != kick.date() else ''
        venue_line = f'The match is listed at {venue}.' if venue else f'{home} are listed as the home side.'
        lines = [
            ('MATCH PREVIEW', [home, 'VS ' + away, game_date.upper()], f'{home} against {away}. Keep an eye on the kickoff time for this one. Here is the confirmed slot on the current fixture list.'),
            ('KICKOFF TIME', [game_date.upper(), utc_time, f'{local} THAILAND'], f'Kickoff is scheduled for {when}, at {kick:%H:%M} U T C. In Thailand that is {local}{day_note}.'),
            ('MATCH TO WATCH', [venue or home, league or 'FOOTBALL FIXTURE'], f'{venue_line} The question I am watching is which side settles first when the pressure comes.'),
            ('MATCHDAY REMINDER', [home, 'VS ' + away, utc_time], f'{home} versus {away}. Put the fixture in the diary and check the linked match centre before kickoff for any schedule changes.'),
        ]
        title = f'{fixture}: Kickoff and Match Preview'
    return {'id': f'espn-{number}-{phase}', 'title':title[:98], 'question':fixture, 'summary':summary,
            'desk':segment, 'source_label':'ESPN match centre', 'sources':[source],
            'hashtags':'#Shorts #FootballNews #Matchday', 'tags':[home, away, fixture, phase, league or 'Football news'],
            'beats':make_beats(number,lines)}


def candidates(now, used, manual_previews):
    days = [now.date() + dt.timedelta(days=delta) for delta in (-1, 0, 1, 2)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        pages = list(executor.map(scoreboard, days))
    unique = {}
    for page in pages:
        for event in page:
            if not isinstance(event, dict):
                continue
            match = parse_event(event, now)
            if match is None:
                continue
            number, _, _, _, _, _, _, phase, _ = match
            if f'espn-{number}-{phase}' not in used and (phase != 'preview' or number not in manual_previews):
                unique[(number, phase)] = match
    ranked = sorted(unique.values(), key=lambda m: (m[-2] != 'result', not bool(m[4]),
                      -m[1].timestamp() if m[-2] == 'result' else m[1].timestamp()))
    return [make_story(match) for match in ranked]

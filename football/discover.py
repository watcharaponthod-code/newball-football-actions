"""Collect recent source links for the Newball editorial queue."""
import concurrent.futures
import datetime as dt
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


SOURCES = (
    ('https://www.uefa.com/uefachampionsleague/news/', r'/news/[a-f0-9]{4}-'),
    ('https://www.uefa.com/womenschampionsleague/news/', r'/news/[a-f0-9]{4}-'),
    ('https://www.uefa.com/news-media/', r'/news/[a-f0-9]{4}-'),
    ('https://www.premierleague.com/en/news', r'/news/\d+'),
    ('https://www.chelseafc.com/en/news', r'/news/article/[^/]+'),
    ('https://www.liverpoolfc.com/news', r'/news/[^/]+'),
)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a' and a.get('href'):
            self.links.append(a['href'])
        if tag == 'meta' and a.get('content'):
            key = a.get('property') or a.get('name') or a.get('itemprop')
            if key:
                self.meta[key.lower()] = a['content']


def fetch(url):
    with urlopen(Request(url, headers={'User-Agent': 'NewballFootballEditorial/1.0'}), timeout=10) as response:
        if urlsplit(response.geturl()).netloc != urlsplit(url).netloc:
            raise ValueError('Source redirected to another domain')
        return response.read(2_500_000).decode('utf-8', 'replace')


def listing(source):
    home, pattern = source
    page = Page()
    try:
        page.feed(fetch(home))
    except (OSError, ValueError):
        return []
    links = {}
    for href in page.links:
        url = urlsplit(urljoin(home, href))
        if url.scheme == 'https' and url.netloc == urlsplit(home).netloc and re.search(pattern, url.path):
            links[url._replace(query='', fragment='').geturl()] = None
    return list(links)[:6]


def article(url):
    try:
        html = fetch(url)
        page = Page()
        page.feed(html)
        title = page.meta.get('og:title') or page.meta.get('twitter:title')
        stamp = next((page.meta[k] for k in ('article:published_time', 'datepublished', 'pubdate') if k in page.meta), None)
        if not stamp:
            match = re.search(r'"datePublished"\s*:\s*"([^"]+)"', html)
            stamp = match[1] if match else None
        if not stamp or not title:
            return None
        date = dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if date.tzinfo is None:
            date = date.replace(tzinfo=dt.timezone.utc)
        now = dt.datetime.now(dt.timezone.utc)
        if now - dt.timedelta(days=4) <= date <= now:
            return {'title': ' '.join(title.split())[:180], 'published': date.isoformat(), 'url': url}
    except (OSError, ValueError):
        return None


RX_FEEDS = (
    ('https://feeds.bbci.co.uk/sport/football/rss.xml', {'www.bbc.co.uk', 'www.bbc.com'}),
    ('https://www.espn.com/espn/rss/soccer/news', {'www.espn.com'}),
    ('https://www.theguardian.com/football/rss', {'www.theguardian.com'}),
)


def feed_stories(feed):
    url, hosts = feed
    now = dt.datetime.now(dt.timezone.utc)
    try:
        items = ElementTree.fromstring(fetch(url)).findall('./channel/item')
    except (OSError, ValueError, ElementTree.ParseError):
        return []
    result = []
    for item in items[:20]:
        link = urlsplit(item.findtext('link', ''))
        title = ' '.join(item.findtext('title', '').split())
        if link.scheme != 'https' or link.netloc not in hosts or not title:
            continue
        try:
            date = parsedate_to_datetime(item.findtext('pubDate', ''))
        except (TypeError, ValueError):
            continue
        if date.tzinfo is not None and now - dt.timedelta(days=3) <= date <= now:
            result.append({'title': title[:180], 'published': date.isoformat(),
                           'url': link._replace(query='', fragment='').geturl()})
    return result


def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        urls = dict.fromkeys(url for links in executor.map(listing, SOURCES) for url in links)
        official = [row for row in executor.map(article, urls) if row]
        editorial = [row for feed in executor.map(feed_stories, RX_FEEDS) for row in feed]
    unique = {row['url']: row for row in (*editorial, *official)}
    newest = sorted(unique.values(), key=lambda row: dt.datetime.fromisoformat(row['published']), reverse=True)
    Path('newball-source-candidates.json').write_text(json.dumps(newest[:20], indent=2) + '\n', encoding='utf-8')
    print(f'Found {len(newest)} dated source links for editorial review')


if __name__ == '__main__':
    main()

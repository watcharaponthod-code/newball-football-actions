"""Private stdio MCP tool run by GitHub Actions for reviewed source footage."""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CATALOG = Path(__file__).resolve().parent / 'footage.json'
TOOLS = [
    {'name': 'search_footage', 'description': 'List reviewed documentary topics and their permitted visual assets',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'download_footage', 'description': 'Download the original file of a reviewed asset by its catalog ID',
     'inputSchema': {'type': 'object', 'properties': {'asset_id': {'type': 'string'}}, 'required': ['asset_id']}},
]


def approved_origin(url):
    return url.scheme == 'https' and url.netloc == 'videos.pexels.com' and url.path.startswith('/video-files/')


def download(asset, directory):
    url = urlsplit(asset['download'])
    if not approved_origin(url):
        raise ValueError('Expected a verified football footage download')
    destination = directory / (asset['id'] + '.mp4')
    with urlopen(Request(url.geturl(), headers={'User-Agent': 'NewballFootballNews/1.0'}), timeout=45) as response:
        if not approved_origin(urlsplit(response.geturl())) or response.headers.get_content_type() != 'video/mp4':
            raise ValueError('Expected an approved MP4 footage response')
        remaining = 60 * 1024 * 1024
        with destination.open('wb') as file:
            for chunk in iter(lambda: response.read(1024 * 1024), b''):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError('Football footage exceeds 60 MiB')
                file.write(chunk)
    return {'path': str(destination), 'credit': asset['credit'], 'source': asset['source']}


def serve(directory):
    topics = json.loads(CATALOG.read_text(encoding='utf-8'))
    assets = {asset['id']: asset for asset in topics}
    for line in sys.stdin:
        request = json.loads(line)
        if 'id' not in request:
            continue
        message = {'jsonrpc': '2.0', 'id': request['id']}
        try:
            method = request['method']
            if method == 'initialize':
                result = {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}},
                          'serverInfo': {'name': 'newball-football-footage', 'version': '1.0.0'}}
            elif method == 'tools/list':
                result = {'tools': TOOLS}
            elif method == 'tools/call':
                params = request['params']
                if params['name'] == 'search_footage':
                    value = topics
                elif params['name'] == 'download_footage':
                    value = download(assets[params['arguments']['asset_id']], directory)
                else:
                    raise ValueError('Unrecognized footage tool')
                result = {'content': [{'type': 'text', 'text': json.dumps(value)}]}
            else:
                raise ValueError('Unrecognized MCP method')
            message['result'] = result
        except (ValueError, KeyError, OSError) as error:
            message['result'] = {'isError': True, 'content': [{'type': 'text', 'text': str(error)}]}
        print(json.dumps(message), flush=True)


if __name__ == '__main__':
    serve(Path(sys.argv[1]))

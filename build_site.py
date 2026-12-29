# -*- coding: utf-8 -*-
"""GitHub 에서 실행: 터미널 자료를 모아 암호화한 뒤 site/ 에 웹사이트를 만든다.

저장소 비밀값(Secrets)
  SITE_PASSWORD  사이트 비밀번호 (12자 이상)
  BOARD_SETTING  항로·설정값 (엑셀을 저장소에 올리지 않기 위해 비밀값으로 받는다)
"""
import base64, gzip, hashlib, json, os, re, shutil, sys

import board
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HERE = os.path.dirname(os.path.abspath(__file__))
SITE, STATE = os.path.join(HERE, 'site'), os.path.join(HERE, 'state', 'state.json')
ITER = 600_000
SALT = hashlib.sha256(('board:' + os.environ.get('GITHUB_REPOSITORY', 'local')).encode()).digest()[:16]


def seal(key, obj):
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, gzip.compress(json.dumps(obj, ensure_ascii=False).encode()), None)
    b = lambda x: base64.b64encode(x).decode()
    return dict(iter=ITER, salt=b(SALT), iv=b(iv), ct=b(ct))


def unseal(key, box):
    raw = AESGCM(key).decrypt(base64.b64decode(box['iv']), base64.b64decode(box['ct']), None)
    return json.loads(gzip.decompress(raw))


def main():
    pw, setting = os.environ.get('SITE_PASSWORD', ''), os.environ.get('BOARD_SETTING', '')
    if len(pw) < 12:
        sys.exit('SITE_PASSWORD 가 없거나 12자보다 짧습니다. Settings > Secrets and variables > Actions 에서 넣어 주세요.')
    try:
        setting = json.loads(gzip.decompress(base64.b64decode(re.sub(r'\s', '', setting), validate=True)))
    except Exception:
        sys.exit('BOARD_SETTING 이 없거나 잘못 붙여넣어졌습니다. 설정값.txt 의 내용을 전부 다시 붙여넣어 주세요.')
    key = hashlib.pbkdf2_hmac('sha256', pw.encode(), SALT, ITER)

    state = dict(history=setting['history'], cache={})
    if os.path.exists(STATE):
        try:
            state = unseal(key, json.load(open(STATE, encoding='utf-8')))
        except InvalidTag:
            print('비밀번호가 바뀌어 지난 이력을 열 수 없습니다. 처음 이력부터 다시 쌓습니다.')

    board.DATA = os.path.join(HERE, 'data')
    os.makedirs(board.DATA, exist_ok=True)
    board.save_json(os.path.join(HERE, 'config.json'), setting['config'])
    board.save_json(os.path.join(board.DATA, 'history.json'), state['history'])
    board.save_json(os.path.join(board.DATA, 'cache.json'), state['cache'])
    board.load_routes = lambda: (setting['routes'], setting['excel'])
    db = board.collect()
    if not any(s['ok'] for s in db['status'].values()):
        sys.exit('모든 터미널 조회에 실패해 사이트를 바꾸지 않습니다.')
    db['web'] = True

    shutil.rmtree(SITE, ignore_errors=True)
    os.makedirs(SITE)
    page = open(os.path.join(HERE, 'page.html'), encoding='utf-8').read()
    page = re.sub(r'<meta name="claude:search"[^>]*>', '<meta name="robots" content="noindex,nofollow">', page)
    with open(os.path.join(SITE, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(page)
    shutil.copy(os.path.join(HERE, 'login.jpg'), SITE)                # 비밀번호 화면 배경
    board.save_json(os.path.join(SITE, 'data.json'), seal(key, db))
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    load = lambda n: board.load_json(os.path.join(board.DATA, n), {})
    board.save_json(STATE, seal(key, dict(history=load('history.json'), cache=load('cache.json'))))


if __name__ == '__main__':
    main()

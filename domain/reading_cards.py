"""凭馆里登记的桥接记录为读者开对读卡，并在题签撤改后续读选路。

每张题签算一站，桥接记录（同版 same / 泛指 broad）算两站之间仍有效的边，
两个方向都认。任一端题签撤票、撤发行或词条修订前移，都会让这条边失效，
与该题签登记在 left 还是 right 无关。
"""
import heapq
import json

from runtime.errors import BusinessError
from runtime.records import expect, pick, read, require, rows

TABLE = 'reading_cards'
# 选路偏好：先把泛指段数压到最少，再把总段数（翻题签次数）压到最少。
BROAD = 1
SAME = 0


def _live_edges(conn):
    """返回当前仍有效的无向边，端点在 left/right 两侧都对称纳入。"""
    bridges = rows(conn, """SELECT * FROM translations WHERE withdrawn=0
        AND decision IN ('same', 'broad') ORDER BY code""")
    names = {row['code']: dict(row) for row in rows(conn, 'SELECT * FROM philatelic_names')}
    issues = {row['code']: dict(row) for row in rows(conn, 'SELECT * FROM postage_issues')}
    edges = {}
    for bridge in bridges:
        left = names.get(bridge['left_name'])
        right = names.get(bridge['right_name'])
        if left is None or right is None:
            continue
        left_issue = issues.get(left['issue'])
        right_issue = issues.get(right['issue'])
        if left_issue is None or right_issue is None:
            continue
        # 无论题签落在记录的哪一侧，撤票、撤发行、修订前移都让整条边过期。
        if left['withdrawn'] or right['withdrawn'] or left_issue['withdrawn'] or right_issue['withdrawn']:
            continue
        if (left['revision'], right['revision']) != (bridge['left_seen'], bridge['right_seen']):
            continue
        kind = BROAD if bridge['decision'] == 'broad' else SAME
        edges[bridge['code']] = {
            'code': bridge['code'],
            'kind': bridge['decision'],
            'cost': kind,
            'ends': (bridge['left_name'], bridge['right_name']),
        }
    return edges


def _adjacency(edges):
    graph = {}
    for edge in edges.values():
        a, b = edge['ends']
        graph.setdefault(a, []).append((b, edge))
        graph.setdefault(b, []).append((a, edge))
    return graph


def find_route(conn, start, end, forbidden=frozenset()):
    """按（泛指段数, 总段数, 站序）字典序找一条不绕回旧站的简单路。"""
    if start == end:
        return None
    edges = _live_edges(conn)
    graph = _adjacency(edges)
    if start not in graph or end not in graph:
        return None
    # 堆项：(泛指段数, 总段数, 边编码序列, 当前站, 已访问站, 边序列)。
    # 前两项是业务偏好；边编码序列保证同成本路线的结果确定、可复现。
    heap = [(0, 0, (), start, (start,), ())]
    best = {}
    while heap:
        broad_count, hop_count, edge_keys, node, path, edge_path = heapq.heappop(heap)
        if node == end:
            return _describe(path, edge_path)
        key = (node, frozenset(path))
        previous = best.get(key)
        if previous is not None and previous <= (broad_count, hop_count):
            continue
        best[key] = (broad_count, hop_count)
        for nxt, edge in graph.get(node, ()):
            if nxt in path or nxt in forbidden:
                continue
            heapq.heappush(
                heap,
                (
                    broad_count + edge['cost'],
                    hop_count + 1,
                    edge_keys + (edge['code'],),
                    nxt,
                    path + (nxt,),
                    edge_path + (edge['code'],),
                ),
            )
    return None


def _describe(path, edge_path):
    edges_used = [
        {'from': path[index], 'to': path[index + 1], 'bridge': code}
        for index, code in enumerate(edge_path)
    ]
    return {'stations': list(path), 'bridges': list(edge_path), 'segments': edges_used}


def _classify_segments(conn, route):
    """用当前在线状态给卡上的每一段补同版/泛指与是否仍有效。"""
    if not route:
        return []
    edges = _live_edges(conn)
    segments = []
    for index, code in enumerate(route['bridges']):
        edge = edges.get(code)
        bridge = pick(conn, 'translations', code)
        if edge is not None:
            kind, live = edge['kind'], True
        elif bridge is not None:
            kind, live = bridge['decision'], False
        else:
            kind, live = 'unknown', False
        segments.append({
            'from': route['stations'][index],
            'to': route['stations'][index + 1],
            'bridge': code,
            'relation': kind,
            'broad': kind == 'broad',
            'live': live,
        })
    return segments


def _load_route(raw):
    return json.loads(raw) if raw else None


def _card_row(conn, code):
    row = pick(conn, TABLE, code)
    if row is None:
        raise BusinessError(f'Unknown reading card {code}', 404, code='unknown_card')
    return row


def _visits(conn, code):
    return [dict(row) for row in conn.execute(
        'SELECT position, name FROM reading_card_visits WHERE card=? ORDER BY position', (code,))]


def open_card(conn, body, role):
    """报卡号和起止题签号开卡；同卡号重试不重复发卡，直接回原卡。"""
    code = read(body, 'code', 'code')
    start = read(body, 'start_name', 'code')
    end = read(body, 'end_name', 'code')
    expect(body, ('code', 'start_name', 'end_name'))
    existing = pick(conn, TABLE, code)
    if existing is not None:
        if (existing['start_name'], existing['end_name']) != (start, end):
            raise BusinessError('Card number was issued for a different start/end pair', code='card_conflict')
        return _present(conn, existing)
    require(conn, 'philatelic_names', start)
    require(conn, 'philatelic_names', end)
    if start == end:
        raise BusinessError('A reading card needs two distinct labels', code='same_endpoint')
    route = find_route(conn, start, end)
    status = 'routed' if route is not None else 'blocked'
    raw = json.dumps(route, ensure_ascii=False, sort_keys=True) if route is not None else ''
    conn.execute(
        'INSERT INTO reading_cards(code, start_name, end_name, status, state, issued_route, active_route)'
        ' VALUES (?, ?, ?, ?, ?, ?, ?)',
        (code, start, end, status, 'reading', raw, raw),
    )
    # 起点视为发卡时已经报到的第一站。
    conn.execute('INSERT INTO reading_card_visits(card, position, name) VALUES (?, 0, ?)', (code, start))
    return _present(conn, _card_row(conn, code))


def check_in(conn, body, role):
    """读者读完一站凭卡号报到，只能按当前路线逐站前进。"""
    code = read(body, 'code', 'code')
    station = read(body, 'station', 'code')
    expect(body, ('code', 'station'))
    card = _card_row(conn, code)
    if card['state'] == 'finished':
        raise BusinessError('This card has finished reading', code='card_finished')
    route = _load_route(card['active_route'])
    if route is None:
        raise BusinessError('No live route to check in against', code='no_route')
    visits = _visits(conn, code)
    current = visits[-1]['name']
    stations = route['stations']
    # 当前站必须仍在当前路线上（发卡路线首站或续读路线的某一站），其后还有未读站。
    if current not in stations:
        raise BusinessError('Active route no longer passes the current station', code='route_drift')
    cursor = stations.index(current)
    ahead = stations[cursor + 1:]
    if not ahead:
        raise BusinessError('All stations on the route are already checked in', code='card_finished')
    expected = ahead[0]
    if station != expected:
        raise BusinessError('Check-in station is not the next station on the route', code='out_of_order')
    require(conn, 'philatelic_names', station, live=True)
    conn.execute('INSERT INTO reading_card_visits(card, position, name) VALUES (?, ?, ?)',
                 (code, len(visits), station))
    state = 'finished' if station == card['end_name'] else 'reading'
    if state == 'finished':
        conn.execute('UPDATE reading_cards SET state=? WHERE code=?', (state, code))
    return _present(conn, _card_row(conn, code))


def reroute(conn, body, role):
    """前方一段失效后续读：从当前站重选，已报到的站不再去，无路则报走不通。"""
    code = read(body, 'code', 'code')
    expect(body, ('code',))
    card = _card_row(conn, code)
    if card['state'] == 'finished':
        raise BusinessError('This card has finished reading', code='card_finished')
    visits = _visits(conn, code)
    current = visits[-1]['name']
    forbidden = frozenset(visit['name'] for visit in visits[:-1])
    require(conn, 'philatelic_names', current, live=True)
    if current == card['end_name']:
        conn.execute('UPDATE reading_cards SET state=? WHERE code=?', ('finished', code))
        return _present(conn, _card_row(conn, code))
    route = find_route(conn, current, card['end_name'], forbidden)
    if route is None:
        conn.execute("UPDATE reading_cards SET status='blocked', active_route='' WHERE code=?", (code,))
    else:
        conn.execute("UPDATE reading_cards SET status='routed', active_route=? WHERE code=?",
                     (json.dumps(route, ensure_ascii=False, sort_keys=True), code))
    return _present(conn, _card_row(conn, code))


def get_card(conn, body, role):
    """凭卡号查发卡时原路线、当前路线、逐段定性和已报到各站。"""
    expect(body, ('code',))
    return _present(conn, _card_row(conn, read(body, 'code', 'code')))


def _present(conn, card):
    issued = _load_route(card['issued_route'])
    active = _load_route(card['active_route'])
    visits = _visits(conn, card['code'])
    return {
        'code': card['code'],
        'start_name': card['start_name'],
        'end_name': card['end_name'],
        'status': card['status'],
        'state': card['state'],
        'issued_route': issued,
        'active_route': active,
        'segments': _classify_segments(conn, active),
        'visited_stations': [visit['name'] for visit in visits],
        'current_station': visits[-1]['name'] if visits else None,
    }

"""对读卡选路、撤票对称失效、报到续读与性能的核对场景。"""
from time import perf_counter

from tests.setup_case import Scenario


def make_issue(case, index, country='FR'):
    code = f'ISS-T{index:02d}'
    case.call('register-issue', {
        'code': code, 'country': country, 'period': 1920 + index, 'face_value': 10 + index,
        'horizontal': 14.0, 'vertical': 13.5, 'printing': '凹版',
        'reference': f'page-{index}',
    })
    return code


def make_name(case, issue, locale, suffix):
    code = f'NAME-{locale}-{suffix}'
    case.call('register-collector-name', {
        'code': code, 'issue': issue, 'locale': locale, 'phrase': f'sujet {suffix}',
        'source': 'fiche', 'certainty': 0.9, 'scope': 'issue',
    })
    return code


def bridge(case, code, left, right, decision='same'):
    case.call('register-translation', {
        'code': code, 'left_name': left, 'right_name': right, 'decision': decision,
        'witness': 'mémo de salle', 'left_seen': 1, 'right_seen': 1,
    })


class ReadingCardTests(Scenario):
    def _build_32_pairs(self):
        """32 对法英题签，每对各两条同版记录，一条法文在左、一条英文在左。"""
        for index in range(1, 33):
            issue = make_issue(self, index, 'FR' if index % 2 else 'GB')
            fr = make_name(self, issue, 'fr', f'P{index:02d}')
            en = make_name(self, issue, 'en', f'P{index:02d}')
            bridge(self, f'BR-L-FR-{index:02d}', fr, en, 'same')   # 法文在左
            bridge(self, f'BR-L-EN-{index:02d}', en, fr, 'same')   # 英文在左
        # 再补 4 条泛指边，使桥接记录总数达到 68。
        hub_issue = make_issue(self, 33)
        zh = make_name(self, hub_issue, 'zh', 'HUB')
        for index in (1, 2, 3, 4):
            fr = f'NAME-fr-P{index:02d}'
            bridge(self, f'BR-BROAD-{index}', fr, zh, 'broad')

    def test_sixty_eight_bridge_records_seeded(self):
        self._build_32_pairs()
        items = self.call('browse-translation', {'limit': 100})['items']
        built = [row for row in items if row['code'].startswith(('BR-L-', 'BR-BROAD-'))]
        self.assertEqual(len(built), 68)

    def test_withdrawing_english_label_expires_both_directions(self):
        self._build_32_pairs()
        # 撤票前：法文在左与英文在左的两条记录都仍对齐。
        for code in ('BR-L-FR-01', 'BR-L-EN-01'):
            self.assertEqual(self.call('inspect-language-bridge', {'code': code})['status'], 'aligned')
        # 英文题签对应的邮票一撤，无论它登记在记录的哪一侧，两条都该过期。
        self.call('withdraw-collector-name', {'code': 'NAME-en-P01', 'if_revision': 1})
        for code in ('BR-L-FR-01', 'BR-L-EN-01'):
            self.assertEqual(self.call('inspect-language-bridge', {'code': code})['status'], 'stale_bridge')
        # 以英文题签为起点（英文在左的记录）也无路可走。
        blocked = self.call('open-reading-card', {
            'code': 'CARD-SYM-01', 'start_name': 'NAME-en-P01', 'end_name': 'NAME-fr-P01'})
        self.assertEqual(blocked['status'], 'blocked')
        self.assertIsNone(blocked['active_route'])

    def test_route_prefers_fewer_broad_segments_then_fewer_stations(self):
        # 法文 FR 到中文 ZH：
        #   路 A 两段全泛指（2 泛指 / 2 段）
        #   路 B 三段里两段同版、一段泛指（1 泛指 / 3 段）
        issue = make_issue(self, 40)
        fr = make_name(self, issue, 'fr', 'A')
        zh = make_name(self, issue, 'zh', 'A')
        de = make_name(self, issue, 'de', 'A')
        en = make_name(self, issue, 'en', 'A')
        bridge(self, 'BR-A-1', fr, de, 'broad')
        bridge(self, 'BR-A-2', de, zh, 'broad')
        bridge(self, 'BR-B-1', fr, en, 'same')
        bridge(self, 'BR-B-2', en, de, 'same')
        bridge(self, 'BR-B-3', de, zh, 'broad')  # 与路 A 共用终点边，泛指段不增加时再比站数
        # 改成不共用：路 B 的泛指段落在 en->zh，确保 B 只有 1 段泛指。
        self.call('withdraw-translation', {'code': 'BR-B-3', 'if_revision': 1})
        bridge(self, 'BR-B-3B', en, zh, 'broad')
        card = self.call('open-reading-card', {
            'code': 'CARD-PREF', 'start_name': fr, 'end_name': zh})
        self.assertEqual(card['status'], 'routed')
        # 少翻一张（2 段）但多走泛指（2 段）的路不选；选泛指更少的 3 段路。
        self.assertEqual(card['active_route']['stations'], [fr, en, zh])
        relations = [segment['relation'] for segment in card['segments']]
        self.assertEqual(relations, ['same', 'broad'])

    def test_fewer_stations_when_broad_count_ties(self):
        issue = make_issue(self, 41)
        fr = make_name(self, issue, 'fr', 'T')
        zh = make_name(self, issue, 'zh', 'T')
        mid1 = make_name(self, issue, 'de', 'T')
        mid2 = make_name(self, issue, 'en', 'T')
        # 一条同版直达（1 段，0 泛指），另一条两段同版（2 段，0 泛指）。
        bridge(self, 'BR-DIRECT', fr, zh, 'same')
        bridge(self, 'BR-LONG-1', fr, mid1, 'same')
        bridge(self, 'BR-LONG-2', mid1, zh, 'same')
        bridge(self, 'BR-OTHER', mid2, zh, 'same')
        card = self.call('open-reading-card', {
            'code': 'CARD-TIE', 'start_name': fr, 'end_name': zh})
        self.assertEqual(card['active_route']['stations'], [fr, zh])

    def test_checkin_then_late_withdrawal_reroutes_without_revisiting(self):
        issue = make_issue(self, 42)
        fr = make_name(self, issue, 'fr', 'R')
        en = make_name(self, issue, 'en', 'R')
        de = make_name(self, issue, 'de', 'R')
        zh = make_name(self, issue, 'zh', 'R')
        # 主路 fr -> en -> zh；备用路 fr -> de -> zh，均同版。
        # 主路桥接编码排在备用路之前，等成本时确定性地选主路。
        bridge(self, 'BR-AAA-MAIN-1', fr, en, 'same')
        bridge(self, 'BR-AAA-MAIN-2', en, zh, 'same')
        bridge(self, 'BR-ZZZ-BACK-1', fr, de, 'same')
        bridge(self, 'BR-ZZZ-BACK-2', de, zh, 'same')
        bridge(self, 'BR-ZZZ-BACK-3', en, de, 'same')  # 续读从 en 出发时接入备用路
        card = self.call('open-reading-card', {
            'code': 'CARD-RR', 'start_name': fr, 'end_name': zh})
        original = [fr, en, zh]
        self.assertEqual(card['active_route']['stations'], original)
        self.assertEqual(card['visited_stations'], [fr])
        # 读者读完 en 报到。
        self.call('check-in-reading-card', {'code': 'CARD-RR', 'station': en})
        # 晚到的撤票让 en->zh 一段失效。
        self.call('withdraw-translation', {'code': 'BR-AAA-MAIN-2', 'if_revision': 1})
        # 发卡时的原路线和已报到各站仍查得到。
        view = self.call('get-reading-card', {'code': 'CARD-RR'})
        self.assertEqual(view['issued_route']['stations'], original)
        self.assertEqual(view['visited_stations'], [fr, en])
        self.assertEqual(view['current_station'], en)
        self.assertFalse(view['segments'][-1]['live'])
        # 续读从当前站 en 走，已走过的 fr 不再去；只能经 de 到 zh。
        rerouted = self.call('reroute-reading-card', {'code': 'CARD-RR'})
        self.assertEqual(rerouted['status'], 'routed')
        self.assertEqual(rerouted['active_route']['stations'][0], en)
        self.assertNotIn(fr, rerouted['active_route']['stations'])
        # 续路首站 en 是当前站、已报到，从第二站起逐站报到。
        for station in rerouted['active_route']['stations'][1:]:
            self.call('check-in-reading-card', {'code': 'CARD-RR', 'station': station})
        done = self.call('get-reading-card', {'code': 'CARD-RR'})
        self.assertEqual(done['state'], 'finished')
        self.assertEqual(done['visited_stations'], [fr, en, de, zh])

    def test_reroute_reports_blocked_when_no_alternative(self):
        issue = make_issue(self, 43)
        fr = make_name(self, issue, 'fr', 'X')
        en = make_name(self, issue, 'en', 'X')
        zh = make_name(self, issue, 'zh', 'X')
        bridge(self, 'BR-X-1', fr, en, 'same')
        bridge(self, 'BR-X-2', en, zh, 'same')
        self.call('open-reading-card', {'code': 'CARD-DEAD', 'start_name': fr, 'end_name': zh})
        self.call('check-in-reading-card', {'code': 'CARD-DEAD', 'station': en})
        self.call('withdraw-translation', {'code': 'BR-X-2', 'if_revision': 1})
        rerouted = self.call('reroute-reading-card', {'code': 'CARD-DEAD'})
        self.assertEqual(rerouted['status'], 'blocked')
        self.assertIsNone(rerouted['active_route'])
        # 原路线仍保留可复核。
        self.assertEqual(rerouted['issued_route']['stations'], [fr, en, zh])

    def test_reopening_with_same_card_number_does_not_duplicate(self):
        issue = make_issue(self, 44)
        fr = make_name(self, issue, 'fr', 'I')
        zh = make_name(self, issue, 'zh', 'I')
        bridge(self, 'BR-IDEM', fr, zh, 'same')
        body = {'code': 'CARD-IDEM', 'start_name': fr, 'end_name': zh}
        first = self.call('open-reading-card', body)
        second = self.call('open-reading-card', body)
        self.assertEqual(first, second)
        self.rejected('open-reading-card',
                      {'code': 'CARD-IDEM', 'start_name': zh, 'end_name': fr}, 'card_conflict')
        # 全店仍是同一张卡，重试没有产生重复发卡。
        self.assertEqual(self.call('get-reading-card', {'code': 'CARD-IDEM'})['start_name'], fr)

    def test_five_cards_median_issue_time_under_35ms(self):
        self._build_32_pairs()
        durations = []
        for run in range(5):
            start = perf_counter()
            self.call('open-reading-card', {
                'code': f'CARD-PERF-{run}', 'start_name': 'NAME-fr-P05', 'end_name': 'NAME-zh-HUB'})
            durations.append((perf_counter() - start) * 1000)
        durations.sort()
        median = durations[len(durations) // 2]
        self.assertLess(median, 35.0, f'median was {median:.2f} ms')

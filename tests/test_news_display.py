import unittest
import sys
from types import ModuleType

# The display tests don't exercise async networking. Keep them runnable when a
# developer's local aiohttp/async_timeout packages are incompatible.
try:
    import aiohttp  # noqa: F401
except Exception:
    aiohttp_stub = ModuleType('aiohttp')
    aiohttp_stub.ClientTimeout = lambda **kwargs: None

    class ClientSession:
        pass

    aiohttp_stub.ClientSession = ClientSession
    sys.modules['aiohttp'] = aiohttp_stub

import news_plus


class NewsSensitiveTermDisplayTests(unittest.TestCase):
    def test_news_html_separates_name_in_title_and_body_only(self):
        item = news_plus.NewsItem(
            title='习近平会见来访代表',
            content='<b>习近平</b>参加活动。',
            video_url='https://example.com/news',
            index=1,
        )

        html = item.to_html()

        self.assertIn('习*近平会见来访代表', html)
        self.assertIn('<b>习*近平</b>参加活动。', html)
        self.assertNotIn('习近平', html)
        self.assertEqual(item.title, '习近平会见来访代表')
        self.assertEqual(item.content, '<b>习近平</b>参加活动。')

    def test_full_and_split_table_of_contents_use_same_display_text(self):
        item = news_plus.NewsItem(
            title='习近平出席会议', content='正文',
            video_url='https://example.com/news', index=1,
        )
        news = news_plus.NewsList(items=[item])

        full_html = news.to_html()
        split_toc = news_plus._generate_toc_for_batch([item])

        self.assertEqual(full_html.count('习*近平出席会议'), 2)
        self.assertIn('习*近平出席会议', split_toc)
        self.assertNotIn('习近平', full_html)
        self.assertNotIn('习近平', split_toc)

    def test_only_target_name_is_rewritten(self):
        text = '新闻内容保持不变；习近平出席会议。'
        self.assertEqual(
            news_plus.separate_sensitive_terms(text),
            '新闻内容保持不变；习*近平出席会议。',
        )


if __name__ == '__main__':
    unittest.main()

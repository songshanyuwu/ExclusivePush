import unittest
import importlib.util
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / 'weather-new.py'
SPEC = importlib.util.spec_from_file_location('weather_new', MODULE_PATH)
weather_new = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(weather_new)


class WeatherSourceTests(unittest.TestCase):
    def test_open_meteo_response_is_normalized(self):
        geocoding = {
            'results': [{
                'name': 'Jinan', 'admin1': 'Shandong', 'country_code': 'CN',
                'latitude': 36.66833, 'longitude': 116.99722,
            }]
        }
        forecast = {
            'current': {'temperature_2m': 3.4, 'relative_humidity_2m': 45},
            'daily': {
                'time': ['2026-12-27', '2026-12-28', '2026-12-29'],
                'weather_code': [0, 2, 3],
                'temperature_2m_max': [4.0, 5.6, 8.1],
                'temperature_2m_min': [-4.0, -2.2, -2.6],
                'wind_speed_10m_max': [8.0, 10.0, 12.0],
                'wind_direction_10m_dominant': [0, 45, 90],
            },
        }
        with patch.object(weather_new, '_get_json', side_effect=[geocoding, forecast]):
            result = weather_new.fetch_open_meteo('101120101')

        self.assertEqual(result['_source'], 'Open-Meteo')
        self.assertEqual(result['cityInfo']['city'], '济南')
        self.assertEqual(result['data']['temperature'], '3')
        self.assertEqual(result['data']['forecast'][0]['type'], '局部多云')
        self.assertEqual(result['data']['forecast'][0]['high'], '高温 6℃')
        self.assertEqual(result['data']['forecast'][0]['low'], '低温 -2℃')

    def test_fetch_weather_falls_back_when_open_meteo_fails(self):
        fallback = {'status': 200, '_source': 'itboy（备用）', 'cityInfo': {'city': '济南'}, 'data': {}}
        with patch.object(weather_new, 'fetch_open_meteo', return_value=None), \
             patch.object(weather_new, 'fetch_itboy', return_value=fallback) as fetch_itboy:
            result = weather_new.fetch_weather('101120101')

        self.assertEqual(result['_source'], 'itboy（备用）')
        fetch_itboy.assert_called_once_with('101120101')

    def test_penglai_geocoding_rejects_same_name_city_outside_shandong(self):
        geocoding = {
            'results': [
                {'name': 'Penglai', 'admin1': 'Sichuan', 'country_code': 'CN',
                 'latitude': 30.58, 'longitude': 105.25},
                {'name': 'Penglai Airport', 'admin1': 'Shandong', 'country_code': 'CN',
                 'latitude': 37.81, 'longitude': 120.81},
            ]
        }
        forecast = {
            'current': {'temperature_2m': 3, 'relative_humidity_2m': 50},
            'daily': {
                'time': ['2026-12-27', '2026-12-28'],
                'weather_code': [0, 1],
                'temperature_2m_max': [4, 5],
                'temperature_2m_min': [-4, -2],
            },
        }
        with patch.object(weather_new, '_get_json', side_effect=[geocoding, forecast]) as get_json:
            result = weather_new.fetch_open_meteo('101120504')

        self.assertEqual(result['cityInfo']['city'], '蓬莱')
        self.assertEqual(get_json.call_args_list[1].args[1]['latitude'], 37.81)

    def test_beijing_municipality_geocoding_is_accepted(self):
        geocoding = {
            'results': [{'name': 'Beijing', 'admin1': 'Beijing Municipality',
                         'country_code': 'CN', 'latitude': 39.9, 'longitude': 116.4}]
        }
        forecast = {
            'current': {},
            'daily': {
                'time': ['2026-12-27', '2026-12-28'],
                'weather_code': [0, 0],
                'temperature_2m_max': [4, 5],
                'temperature_2m_min': [-4, -2],
            },
        }
        with patch.object(weather_new, '_get_json', side_effect=[geocoding, forecast]):
            result = weather_new.fetch_open_meteo('101010300')

        self.assertEqual(result['cityInfo']['city'], '北京')

    def test_open_meteo_exception_also_falls_back(self):
        fallback = {'status': 200, '_source': 'itboy（备用）', 'cityInfo': {'city': '济南'}, 'data': {}}
        with patch.object(weather_new, 'fetch_open_meteo', side_effect=ValueError('bad payload')), \
             patch.object(weather_new, 'fetch_itboy', return_value=fallback):
            result = weather_new.fetch_weather('101120101')

        self.assertEqual(result['_source'], 'itboy（备用）')

    def test_city_card_shows_selected_source(self):
        weather = {
            '_source': 'Open-Meteo',
            'cityInfo': {'parent': '山东', 'city': '济南'},
            'data': {
                'temperature': '3', 'forecast': [
                    {'type': '晴', 'high': '高温 6℃', 'low': '低温 -2℃'}
                ],
            },
        }
        html = weather_new.city_block_html(weather, '济南', n_days=1)
        self.assertIn('数据源 Open-Meteo', html)
        self.assertIn('高温', html)


if __name__ == '__main__':
    unittest.main()

import unittest

from app.osm_gyms import collect


class OsmGymTest(unittest.TestCase):
    def test_keeps_named_gyms_deduplicates_nearby_objects_and_skips_rocks(self):
        def element(key, latitude, name, **tags):
            return {"type": "node", "id": key, "lat": latitude, "lon": 37.0,
                    "tags": {"sport": "climbing", "name": name, **tags}}

        snapshot = {
            "RU": [element(1, 55.0, "Скалодром Север", indoor="yes"),
                   element(2, 55.0001, "Скалодром «Север»", building="yes"),
                   element(3, 55.1, "Скалодром Север", indoor="yes"),
                   element(4, 55.2, "Скала", natural="cliff", leisure="sports_centre"),
                   element(5, 55.3, "Скалодром на улице", outdoor="yes", leisure="sports_centre")],
            "TR": [element(6, 40.0, "Kısakaya Tırmanış Evi", leisure="sports_centre")],
        }
        groups, report = collect(snapshot)
        self.assertEqual([[gym.key for gym in group] for group in groups], [["node/1", "node/2"], ["node/3"], ["node/6"]])
        self.assertEqual(report["RU"]["indoor_candidates"], 3)
        with self.assertRaisesRegex(ValueError, "No confirmed indoor candidates in TR"):
            collect({**snapshot, "TR": []})

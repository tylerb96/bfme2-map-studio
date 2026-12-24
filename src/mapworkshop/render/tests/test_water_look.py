"""render.water_look: each water area's look from its model, and whether the map's water mirrors."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from mapworkshop.render import water_look

LAKE = dict(MaterialColorDiffuse=(0., .1, .2, 1.), ReflectionStrength=(.8,), BumpUVScale=(1.2, 1.2, 0., 0.),
            WaterEnvTexture='Env.tga', WaveTexture='None')


class WaterLookTests(unittest.TestCase):
    def look(self, rows, ini='', names=('StandingWaterAreas',)):
        m = SimpleNamespace(names=dict(enumerate(names)), chunks=[SimpleNamespace(name_id=i) for i in range(len(names))])
        assets = SimpleNamespace(image=lambda name: np.zeros((2, 2, 4), 'u1'), ini_text=lambda name: (
            'WaterTransparency\n  ReflectionOn = No ;the default\nEnd\n'))
        read = lambda _, name: rows if name == 'StandingWaterAreas' else dict(water_max_alpha_depth=12., deep_water_alpha=.9)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(water_look.sections, 'read', read), \
                mock.patch.object(water_look.GameAssets, 'shared', lambda: assets), \
                mock.patch.object(water_look, '_constants', lambda a, model: LAKE if model == water_look.PLAIN else {}):
            data = water_look.water_look(m, ini, Path(folder))
            return data, sorted(p.name for p in Path(folder).iterdir())

    def test_areas_keep_their_order_and_an_unknown_model_looks_like_a_pond(self):
        rows = [dict(water_height=h, shader=s, depth_colors='Depth.tga') for h, s in ((40, 'wtr_riv_pond.W3D'), (90, 'odd.W3D'))]
        data, files = self.look(rows)
        self.assertEqual([a['height'] for a in data['areas']], [40., 90.])
        self.assertEqual([a['mirror'] for a in data['areas']], [.8, .8])
        self.assertEqual((data['opaque_depth'], data['deep_alpha']), (12., .9))
        self.assertIsNone(data['areas'][0]['wave'])
        self.assertEqual(files, ['water_depth.png', 'water_env.png'])

    def test_the_maps_own_ini_turns_the_mirror_on(self):
        rows = [dict(water_height=40, shader='wtr_riv_pond.W3D', depth_colors='')]
        self.assertFalse(self.look(rows)[0]['mirrors'])
        self.assertTrue(self.look(rows, 'WaterTransparency\n  ReflectionOn = Yes\nEnd\n')[0]['mirrors'])

    def test_no_water_no_look(self):
        self.assertIsNone(self.look([])[0])
        self.assertIsNone(self.look([], names=('HeightMapData',))[0])


if __name__ == '__main__':
    unittest.main()

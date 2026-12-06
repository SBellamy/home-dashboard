"""The starter scene library, saved as native Home Assistant scene entities."""
import colorsys


def scene(key, name, category, description, brightness, colors, kelvin=None):
    return dict(key=key, name=name, category=category, description=description,
                brightness=brightness, colors=colors, kelvin=kelvin,
                config_id=f'ratnest_{key}')


SCENES = [
    scene('evening', 'Evening', 'Everyday', 'Warm white, turned down.', 45, ['#ffc078'], 2700),
    scene('focus', 'Focus', 'Everyday', 'Bright, clean white.', 90, ['#e0eeff'], 4000),
    scene('reading', 'Reading', 'Everyday', 'Comfortable light for a few chapters.', 75, ['#ffe0ab'], 3200),
    scene('daylight', 'Daylight', 'Everyday', 'Crisp white to wake up the room.', 100, ['#d8edff'], 5500),
    scene('cozy', 'Cozy', 'Everyday', 'A soft, warm glow.', 30, ['#ffa64a'], 2200),
    scene('movie', 'Movie night', 'Everyday', 'Low amber for the screen.', 12, ['#ff702b']),
    scene('nightlight', 'Nightlight', 'Everyday', 'Just enough to find your way.', 3, ['#ff8a38']),
    scene('unwind', 'Unwind', 'Everyday', 'Dim lavender. Take a breath.', 25, ['#976cdf']),
    scene('green', 'Green', 'Colors', 'The whole room, green.', 70, ['#30ef65']),
    scene('forest', 'Forest', 'Colors', 'Deep greens and a little lime.', 45, ['#1fa45b', '#8bd443', '#24c982']),
    scene('blue', 'Blue', 'Colors', 'A rich, cool blue.', 60, ['#346dff']),
    scene('purple', 'Purple', 'Colors', 'Deep violet everywhere.', 55, ['#a444ff']),
    scene('pink', 'Pink', 'Colors', 'A rosy pink glow.', 60, ['#ff57a5']),
    scene('red', 'Red', 'Colors', 'Deep red, easy on the brightness.', 40, ['#ff2929']),
    scene('amber', 'Amber', 'Colors', 'A golden orange glow.', 50, ['#ffac38']),
    scene('party', 'Party', 'Mixes', 'Pink, blue, green, and gold.', 80, ['#ff36ae', '#3978ff', '#40ef78', '#ffbd36']),
    scene('sunset', 'Sunset', 'Mixes', 'Orange, peach, and a pink sky.', 50, ['#ff662e', '#ffb36b', '#f35d96', '#bb68de']),
    scene('ocean', 'Ocean', 'Mixes', 'Blue water and cool turquoise.', 50, ['#2266eb', '#23b4d2', '#23d0ae', '#338bdd']),
    scene('aurora', 'Aurora', 'Mixes', 'Northern greens and violet.', 55, ['#32dba5', '#8860e5', '#48b4c9', '#ae60ce']),
    scene('cyberpunk', 'Cyberpunk', 'Mixes', 'Hot pink meets electric blue.', 65, ['#ff2cba', '#336cff', '#b83dff', '#1bd6f0']),
]
BY_KEY = {item['key']: item for item in SCENES}
BY_CONFIG_ID = {item['config_id']: item for item in SCENES}


def scene_config(preset, lights):
    """Convert presets to HA states, using each bulb's supported color mode."""
    entities = {}
    for index, light in enumerate(sorted(lights, key=lambda x: x['entity_id'])):
        modes = light.get('supported_color_modes', [])
        state = {'state': 'on'}
        if any(mode != 'onoff' for mode in modes):
            state['brightness'] = round(preset['brightness'] * 255 / 100)
        if preset['kelvin'] and 'color_temp' in modes:
            state.update(color_mode='color_temp', color_temp_kelvin=max(
                light.get('min_color_temp_kelvin', 2000), min(
                    light.get('max_color_temp_kelvin', 6500), preset['kelvin'])))
        else:
            color = preset['colors'][index % len(preset['colors'])].lstrip('#')
            rgb = tuple(int(color[i:i+2], 16) for i in (0, 2, 4))
            if 'hs' in modes:
                hue, saturation, _ = colorsys.rgb_to_hsv(*(v / 255 for v in rgb))
                state.update(color_mode='hs', hs_color=[round(hue*360, 2), round(saturation*100, 2)])
            elif 'rgb' in modes:
                state.update(color_mode='rgb', rgb_color=list(rgb))
        entities[light['entity_id']] = state
    return {'name': preset['name'], 'icon': 'mdi:palette', 'entities': entities}


def summarize_scenes(states):
    registered = {x.get('attributes', {}).get('id'): x for x in states
                  if x.get('entity_id', '').startswith('scene.')}
    result = []
    for preset in SCENES:
        entity = registered.get(preset['config_id'])
        result.append({key: preset[key] for key in ['key', 'name', 'category', 'description', 'colors']} | {
            'entity_id': entity['entity_id'] if entity else None,
            'available': bool(entity and entity['state'] != 'unavailable'),
            'last_activated': entity['state'] if entity and entity['state'] not in ['unknown', 'unavailable'] else None,
        })
    return result

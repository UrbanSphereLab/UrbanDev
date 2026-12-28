"""Collision for static study geometry and the PIE walking probe."""
import math
import re


WORKSHOP_PARTS = ('Workshop', 'Entrance')


def fit_walking_capsule(ue, pawn, capsule):
    """Keep the sole height when the stock character expands after spawn, in cm."""
    def measure():
        p = pawn.get_actor_location()
        height = capsule.get_scaled_capsule_half_height()
        return dict(center=[p.x, p.y, p.z], halfHeight=height, bottom=p.z-height)

    before = measure()
    delta = 92.5 - before['halfHeight']
    if (not 0 <= delta <= 6 or not capsule.get_scaled_capsule_radius() >= 30.
            or not all(map(math.isfinite, before['center']))):
        raise RuntimeError('Unexpected stock capsule size or spawn position')
    target = list(before['center'])
    target[2] += delta
    if delta:
        # The final top rises by twice the half-height difference. Sweep the
        # wider stock capsule through the entire added height before resizing.
        for step, expected in ((2*delta, target[2]+delta), (-delta, target[2])):
            pawn.add_actor_world_offset(ue.Vector(0., 0., step), True, False)
            if not math.dist(measure()['center'], [*target[:2], expected]) <= .01:
                raise RuntimeError('Cannot expand the walking capsule under this obstruction')
    capsule.set_capsule_size(30., 92.5, True)
    after = measure()
    if (not math.dist(after['center'], target) <= .01
            or not abs(after['bottom'] - before['bottom']) <= .01
            or after['halfHeight'] != 92.5 or capsule.get_scaled_capsule_radius() != 30.):
        raise RuntimeError('Walking capsule moved or resized incorrectly')
    return dict(before=before, after=after, upwardSweepCm=2*delta, riseCm=delta)


def surface_path(name, digest):
    if not re.fullmatch('[A-Za-z0-9_]+', name) or not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('Invalid surface key')
    return '/Game/WalkKit/W11' + digest[:20] + '/' + name


def prepare_mesh(ue, mesh, name, row):
    mode = row.get('collision', 'imported')
    if mode in ('imported', 'none'):
        return mesh
    if mode != 'surface' or len(row['poses']) != 1 or row['type'] not in ('building', 'fixture'):
        raise ValueError('Invalid static surface specification for ' + name)
    return prepare_surface(ue, mesh, name, row['sha256'])


def prepare_surface(ue, mesh, name, digest):
    # Reusing a previously prepared asset is safe only if its collision survived reload.
    lib = ue.EditorAssetLibrary
    path = surface_path(name, digest)
    cached = lib.does_asset_exist(path)
    copy = lib.load_asset(path) if cached else lib.duplicate_loaded_asset(mesh, path)
    if not isinstance(copy, ue.StaticMesh) or copy.get_path_name() != path + '.' + name:
        raise RuntimeError('Could not isolate collision for ' + name)
    body = copy.get_editor_property('body_setup')
    if not body:
        raise RuntimeError('Missing body setup for ' + name)
    flag = ue.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE
    if not cached:
        body.set_editor_property('collision_trace_flag', flag)
        if not lib.save_loaded_asset(copy, False):
            raise RuntimeError('Could not save collision for ' + name)
    if body.get_editor_property('collision_trace_flag') != flag:
        raise RuntimeError('Cached surface has different collision for ' + name)
    ue.log('Tide collider ' + copy.get_path_name())
    return copy


def workshop_mode(layout):
    """The wall and the recessed entrance can each create a false barrier."""
    mode = layout.get('workshopCollision', 'imported')
    if mode not in ('imported', 'surface'):
        raise ValueError('Invalid workshop collision mode')
    return mode


def verify_workshop(layout, records):
    """Check both receipt entries before loading or publishing a street view."""
    mode = workshop_mode(layout)
    for name in WORKSHOP_PARTS:
        row = records[name]
        if row.get('collision', 'imported') != mode:
            raise ValueError('Workshop collision changed on ' + name)
        if mode == 'surface' and row['path'] != surface_path(name, row['sha256']) + '.' + name:
            raise ValueError('Incorrect workshop surface on ' + name)


def check_workshop(ue, scene, layout, records):
    verify_workshop(layout, records)
    if workshop_mode(layout) == 'surface':
        for name in WORKSHOP_PARTS:
            component = scene[name].get_component_by_class(ue.StaticMeshComponent)
            if component.get_editor_property('static_mesh').get_path_name() != records[name]['path']:
                raise RuntimeError('Wrong workshop mesh on ' + name)
            check(ue, component, 'surface')


def configure(ue, component, mode):
    if mode == 'surface':
        component.set_collision_profile_name('BlockAll')
        component.set_collision_enabled(ue.CollisionEnabled.QUERY_AND_PHYSICS)
    elif mode == 'none':
        # A saved BlockAll profile can restore the defaults when UE reloads the map.
        component.set_collision_profile_name('NoCollision')
        component.set_collision_enabled(ue.CollisionEnabled.NO_COLLISION)
    check(ue, component, mode)


def check(ue, component, mode):
    if mode == 'imported':
        return
    if mode == 'surface':
        mesh = component.get_editor_property('static_mesh')
        body = mesh.get_editor_property('body_setup')
        if (body and body.get_editor_property('collision_trace_flag') ==
                ue.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE and
                component.get_collision_enabled() == ue.CollisionEnabled.QUERY_AND_PHYSICS and
                str(component.get_collision_profile_name()) == 'BlockAll'):
            return
    if (mode == 'none' and component.get_collision_enabled() == ue.CollisionEnabled.NO_COLLISION
            and str(component.get_collision_profile_name()) == 'NoCollision'):
        return
    raise RuntimeError(f'Expected {mode} on {component.get_path_name()}, got '
                       f'{component.get_collision_profile_name()} / {component.get_collision_enabled()}')

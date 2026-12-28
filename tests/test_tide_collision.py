from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call

from island_harness.ue_collision import (
    check, check_workshop, configure, fit_walking_capsule, prepare_mesh, prepare_surface,
    surface_path, verify_workshop, workshop_mode,
)


class Mesh:
    def __init__(self, path):
        self.path = path
        self.body = {"collision_trace_flag": "convex"}

    def get_path_name(self):
        return self.path

    def get_editor_property(self, name):
        if name != "body_setup":
            raise KeyError(name)
        return SimpleNamespace(get_editor_property=self.body.get, set_editor_property=self.body.__setitem__)


class CollisionTest(unittest.TestCase):
    def setUp(self):
        self.lib = lib = Mock()
        self.ue = SimpleNamespace(
            StaticMesh=Mesh, EditorAssetLibrary=lib, log=Mock(),
            CollisionTraceFlag=SimpleNamespace(CTF_USE_COMPLEX_AS_SIMPLE="triangles"),
            CollisionEnabled=SimpleNamespace(QUERY_AND_PHYSICS="solid", NO_COLLISION="off"))
        self.raw = Mesh("/Game/BlockKit/source")
        self.row = dict(type="fixture", poses=[[0, 0, 0, 0, 1]], sha256="a"*64, collision="surface")
        lib.does_asset_exist.return_value = False
        lib.duplicate_loaded_asset.side_effect = lambda mesh, key: Mesh(key+".SideApron")
        lib.save_loaded_asset.return_value = True
        self.actor = Mock()
        self.actor.get_path_name.return_value = "shoulder"

    def test_height_adjustment_preserves_bottom_and_uses_a_sweep(self):
        self.ue.Vector = lambda x, y, z: (x, y, z)
        for height in (88., 92.5):
            with self.subTest(height=height):
                start = SimpleNamespace(x=5., y=7., z=height+2.19)
                end = SimpleNamespace(x=5., y=7., z=94.69)
                peak = SimpleNamespace(x=5., y=7., z=99.19)
                positions = [start, peak, end, end] if height == 88. else [start, end]
                self.actor.get_actor_location.side_effect = positions
                capsule = Mock()
                capsule.get_scaled_capsule_half_height.side_effect = [height]*(len(positions)-1)+[92.5]
                capsule.get_scaled_capsule_radius.side_effect = [34., 30.]
                result = fit_walking_capsule(self.ue, self.actor, capsule)
                self.assertAlmostEqual(result["before"]["bottom"], 2.19)
                self.assertAlmostEqual(result["after"]["bottom"], 2.19)
                if height == 88.:
                    self.assertEqual(self.actor.add_actor_world_offset.call_args_list, [
                        call((0., 0., 9.), True, False), call((0., 0., -4.5), True, False)])
                else:
                    self.actor.add_actor_world_offset.assert_not_called()
                self.actor.reset_mock()

    def test_low_headroom_or_unknown_scale_stops_expansion(self):
        self.ue.Vector = lambda x, y, z: (x, y, z)
        self.actor.get_actor_location.return_value = SimpleNamespace(x=5., y=7., z=90.)
        for height in (88., 52., 100., float("nan")):
            with self.subTest(height=height):
                capsule = Mock()
                capsule.get_scaled_capsule_half_height.return_value = height
                capsule.get_scaled_capsule_radius.return_value = 34.
                with self.assertRaises(RuntimeError):
                    fit_walking_capsule(self.ue, self.actor, capsule)
                capsule.set_capsule_size.assert_not_called()

    def test_partial_headroom_does_not_allow_top_to_clip_ceiling(self):
        self.ue.Vector = lambda x, y, z: (x, y, z)
        capsule = Mock()
        capsule.get_scaled_capsule_half_height.return_value = 88.
        capsule.get_scaled_capsule_radius.return_value = 34.
        # A 4.5 cm centre displacement fits, but the full top needs 9 cm.
        self.actor.get_actor_location.side_effect = [
            SimpleNamespace(x=5., y=7., z=z) for z in (90., 96.)]
        with self.assertRaisesRegex(RuntimeError, "obstruction"):
            fit_walking_capsule(self.ue, self.actor, capsule)
        capsule.set_capsule_size.assert_not_called()

    def test_isolated_surface_cache_survives_reload_without_editing_source(self):
        mesh = prepare_mesh(self.ue, self.raw, "SideApron", self.row)
        self.assertEqual(self.raw.body["collision_trace_flag"], "convex")
        self.assertEqual(mesh.body["collision_trace_flag"], "triangles")
        self.lib.does_asset_exist.return_value = True
        self.lib.load_asset.return_value = mesh
        self.assertIs(mesh, prepare_mesh(self.ue, self.raw, "SideApron", self.row))
        self.lib.duplicate_loaded_asset.assert_called_once()
        self.lib.save_loaded_asset.assert_called_once_with(mesh, False)
        self.actor.get_editor_property.return_value = mesh
        self.actor.get_collision_enabled.return_value = "solid"
        self.actor.get_collision_profile_name.return_value = "BlockAll"
        configure(self.ue, self.actor, "surface")
        self.actor.set_collision_profile_name.assert_called_once_with("BlockAll")
        mesh.body["collision_trace_flag"] = "convex"
        with self.assertRaises(RuntimeError):
            prepare_mesh(self.ue, self.raw, "SideApron", self.row)
        with self.assertRaises(RuntimeError):
            check(self.ue, self.actor, "surface")

    def test_decorative_groundcover_disables_collision_only_on_component(self):
        for row in ({}, {"collision": "none"}):
            self.assertIs(prepare_mesh(self.ue, self.raw, "grass", row), self.raw)
        self.lib.duplicate_loaded_asset.assert_not_called()
        self.actor.get_collision_enabled.return_value = "off"
        self.actor.get_collision_profile_name.return_value = "NoCollision"
        configure(self.ue, self.actor, "none")
        self.actor.set_collision_profile_name.assert_called_once_with("NoCollision")
        self.actor.set_collision_enabled.assert_called_once_with("off")
        self.actor.set_editor_property.assert_not_called()
        self.actor.get_collision_profile_name.return_value = "BlockAll"
        with self.assertRaises(RuntimeError):
            check(self.ue, self.actor, "none")
        self.actor.get_collision_profile_name.return_value = "NoCollision"
        self.actor.get_collision_enabled.return_value = "solid"
        with self.assertRaises(RuntimeError):
            check(self.ue, self.actor, "none")

    def test_invalid_rows_cannot_write_assets(self):
        for key, change in [("a/b", {}), ("x", {"type": "plant"}), ("x", {"poses": [[], []]}),
                            ("x", {"sha256": "../wrong"}), ("x", {"collision": "unknown"})]:
            with self.subTest(key=key, change=change), self.assertRaises(ValueError):
                prepare_mesh(self.ue, self.raw, key, dict(self.row, **change))
        self.lib.duplicate_loaded_asset.assert_not_called()
        self.lib.save_loaded_asset.assert_not_called()

    def test_workshop_collision_is_a_pair(self):
        records = {"Workshop": {}, "Entrance": {}}
        self.assertEqual(workshop_mode({}), "imported")
        check_workshop(self.ue, {}, {}, records)
        for mode in ("none", "convex", None):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                verify_workshop({"workshopCollision": mode}, records)
        self.assertEqual(surface_path("Entrance", "b"*64), "/Game/WalkKit/W11"+"b"*20+"/Entrance")
        records["Entrance"] = dict(sha256="b"*64, collision="surface",
                                   path=surface_path("Entrance", "b"*64)+".Entrance")
        for layout in ({}, {"workshopCollision": "surface"}):
            with self.assertRaises(ValueError):
                verify_workshop(layout, records)

    def test_both_recessed_surfaces_must_survive_reload(self):
        layout = {"workshopCollision": "surface"}
        scene, records, components = {}, {}, {}
        self.ue.StaticMeshComponent = object
        self.lib.duplicate_loaded_asset.side_effect = lambda mesh, key: Mesh(key+"."+key.split("/")[-1])
        for name, digest in [("Workshop", "a"*64), ("Entrance", "b"*64)]:
            mesh = prepare_surface(self.ue, self.raw, name, digest)
            records[name] = dict(sha256=digest, collision="surface", path=mesh.path)
            component = components[name] = Mock()
            component.get_editor_property.return_value = mesh
            component.get_collision_enabled.return_value = "solid"
            component.get_collision_profile_name.return_value = "BlockAll"
            scene[name] = Mock()
            scene[name].get_component_by_class.return_value = component
        self.assertEqual(self.raw.body["collision_trace_flag"], "convex")
        self.assertEqual(self.lib.duplicate_loaded_asset.call_count, 2)
        check_workshop(self.ue, scene, layout, records)
        for name, comp in components.items():
            with self.subTest(name=name):
                old = comp.get_editor_property.return_value
                comp.get_editor_property.return_value = self.raw
                with self.assertRaisesRegex(RuntimeError, "Wrong workshop mesh"):
                    check_workshop(self.ue, scene, layout, records)
                comp.get_editor_property.return_value = old
                old.body["collision_trace_flag"] = "convex"
                with self.assertRaisesRegex(RuntimeError, "Expected surface"):
                    check_workshop(self.ue, scene, layout, records)
                old.body["collision_trace_flag"] = "triangles"
                changed = dict(records)
                changed[name] = dict(records[name], sha256="c"*64)
                with self.assertRaisesRegex(ValueError, "Incorrect workshop surface"):
                    verify_workshop(layout, changed)

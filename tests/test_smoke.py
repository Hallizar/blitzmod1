from blitzmod.sc2.keyedarchive import KeyedArchive, Variant
from blitzmod.sc2.model import SceneFile, SceneNode, VertexFormat, vertex_stride
from blitzmod.sc2.reader import read_scene
from blitzmod.sc2.writer import write_scene


def _archive(class_name: str, node_id: int) -> KeyedArchive:
    archive = KeyedArchive()
    archive.set("##name", Variant.string(class_name))
    archive.set("#id", Variant.uint64(node_id))
    archive.set("#childrenCount", Variant.int32(0))
    return archive


def test_scene_roundtrip_preserves_serialized_bytes():
    tags = KeyedArchive()
    tags.set("fixture", Variant.string("smoke-test"))
    scene = SceneFile(
        version=14,
        node_count=1,
        version_tags=tags,
        descriptor_raw=b"",
        data_nodes=[SceneNode(_archive("FixtureDataNode", 11))],
        roots=[SceneNode(_archive("FixtureRoot", 21))],
    )

    encoded = write_scene(scene)
    decoded = read_scene(encoded)

    assert decoded.version == 14
    assert len(decoded.data_nodes) == 1
    assert len(decoded.roots) == 1
    assert write_scene(decoded) == encoded


def test_vertex_stride_matches_supported_attribute_flags():
    fmt = int(VertexFormat.VERTEX | VertexFormat.NORMAL | VertexFormat.TEXCOORD0)
    assert vertex_stride(fmt) == 12 + 12 + 8

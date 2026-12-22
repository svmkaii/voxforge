import numpy as np
import onnx
import onnxruntime as ort

from voxforge.onnx_tuning import realtime_contentvec


def test_contentvec_cache_preserves_graph_and_applies_real_ort_thread_options(tmp_path, monkeypatch):
    graph = onnx.helper.make_graph(
        [onnx.helper.make_node('Mul', ['x', 'weight'], ['y'])], 'fixture',
        [onnx.helper.make_tensor_value_info('x', onnx.TensorProto.FLOAT, [1])],
        [onnx.helper.make_tensor_value_info('y', onnx.TensorProto.FLOAT, [1])],
        [onnx.numpy_helper.from_array(np.array([2], np.float32), 'weight')],
    )
    model = onnx.helper.make_model(graph, opset_imports=[onnx.helper.make_opsetid('', 17)])
    model.ir_version = 9
    source = tmp_path / 'original.onnx'
    onnx.save_model(model, source)
    before = source.read_bytes()
    tuned = realtime_contentvec(source, tmp_path / 'cache')
    assert source.read_bytes() == before
    assert onnx.load(tuned).graph.SerializeToString() == model.graph.SerializeToString()
    stamp = tuned.stat().st_mtime_ns
    assert realtime_contentvec(source, tmp_path / 'cache') == tuned
    assert tuned.stat().st_mtime_ns == stamp
    monkeypatch.setenv('ORT_LOAD_CONFIG_FROM_MODEL', '1')
    session = ort.InferenceSession(str(tuned), providers=['CPUExecutionProvider'])
    options = session.get_session_options()
    assert options.intra_op_num_threads == 2
    assert options.inter_op_num_threads == 1
    assert options.execution_mode == ort.ExecutionMode.ORT_SEQUENTIAL
    np.testing.assert_array_equal(session.run(None, {'x': np.array([3], np.float32)})[0], [6])
    model.producer_name = 'changed source'
    onnx.save_model(model, source)
    assert realtime_contentvec(source, tmp_path / 'cache') != tuned

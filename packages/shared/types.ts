export interface Profile {
  input_device: number | null; output_device: number | null; monitor_device: number | null;
  input_identity: string | null; output_identity: string | null; monitor_identity: string | null;
  sample_rate: 24000 | 48000; block_frames: number; queue_blocks: number;
  playback_buffer_blocks: number; voice_leveling: boolean;
  input_gain_db: number; output_gain_db: number; gate_db: number;
  mute: boolean; monitoring: boolean; conversion: boolean; model_id: string | null;
  engine_url: string; transport: 'socketio' | 'http'; gpu_id: number; require_directml: boolean;
  pitch: number; index_rate: number; protect: number; context_frames: number;
  f0: 'rmvpe_onnx' | 'harvest' | 'dio';
}
export interface Device {
  id: number; name: string; host: string; input_channels: number; output_channels: number;
  sample_rate: number; virtual_cable: boolean; identity: string;
}
export interface VoiceModel {
  id: string; name: string; file: string; format: string; size: number; sha256: string;
  provenance: string; category: string; created_at: string; favorite: boolean; validation: string;
  synthetic_label: string; description?: string;
  index_file?: string | null;
}
export interface Status {
  running: boolean; conversion?: boolean; mute?: boolean; error: string | null;
  input_db: number; output_db: number; backend: string; waveform: number[];
  process_cpu_percent?: number; process_ram_bytes?: number;
  gpu_usage_percent?: number | null; gpu_vram_used_bytes?: number | null;
  buffer_ms?: number; capture_reported_ms?: number | null; playback_reported_ms?: number | null;
  engine_roundtrip_ms?: number | null; engine_main_ms?: number | null; preprocess_ms?: number | null;
  callback_to_output_ms?: number | null; total_loopback_ms?: number | null;
  output_underruns?: number; capture_dropped?: number; output_dropped?: number; clipped_samples?: number;
  processed_blocks?: number;
  monitor_underruns?: number; monitor_dropped?: number;
  engine_runtime?: { state: string; error: string | null; managed: boolean } | null;
  playback_buffering?: boolean;
  playback_reserve_ms?: number;
  engine_realtime_ratio?: number;
  voice_gain_db?: number;
  engine_report?: EngineReport;
}
export interface EngineReport {
  connected: boolean; initialized: boolean; backend: string; providers: string[];
  components: Record<string, unknown>; reference_commit: string;
  source_format?: string; execution_format?: string; optimized?: boolean; source_model_id?: string;
}
export interface Diagnostics {
  system: string; release: string; python: string; onnxruntime: string;
  available_providers: string[]; gpu: { adapters: { Name: string; DriverVersion: string }[]; reason: string };
  devices: Device[]; audio_error: string | null; free_disk_bytes: number;
  ram_bytes: number; data_directory: string; virtual_cable_found: boolean; privacy: string;
}

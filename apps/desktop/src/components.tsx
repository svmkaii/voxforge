import type { Device } from '../../../packages/shared/types';

export function Meter({ value, label }: { value: number; label: string }) {
  const percent = Math.min(100, Math.max(0, (value + 60) / 60 * 100));
  return <div className="meter"><div className="meter-label"><span>{label}</span><span>{value.toFixed(1)} dBFS</span></div>
    <div className="meter-track"><div style={{ width: `${percent}%` }} /></div></div>;
}

export function DeviceSelect({ label, value, items, onChange, disabled }: {
  label: string; value: number | null; items: Device[]; onChange: (value: string) => void; disabled?: boolean;
}) {
  return <label className="field"><span>{label}</span>
    <select value={value ?? ''} onChange={e => onChange(e.target.value)} disabled={disabled}>
      <option value="">Sélectionner un périphérique</option>
      {[...items].sort((a, b) => Number(b.host.includes('WASAPI')) - Number(a.host.includes('WASAPI')))
        .map(device => <option key={device.id} value={device.id}>{device.name} · {device.host}{device.host.includes('WASAPI') ? ' (recommandé)' : ''}</option>)}
    </select></label>;
}

export function Slider({ label, hint, value, min, max, step = 1, unit, onChange, disabled }: {
  label: string; hint: string; value: number; min: number; max: number; step?: number; unit?: string;
  onChange: (value: number) => void; disabled?: boolean;
}) {
  return <label className="slider-field"><div><span>{label}</span><strong>{value} {unit}</strong></div>
    <input type="range" min={min} max={max} step={step} value={value} disabled={disabled}
      onChange={e => onChange(Number(e.target.value))} />
    <small>{hint}</small></label>;
}

export function Waveform({ samples }: { samples: number[] }) {
  const path = samples.length > 1 ? samples.map((sample, index) =>
    `${index ? 'L' : 'M'} ${index / (samples.length - 1) * 1000} ${70 - sample * 60}`).join(' ') : 'M 0 70 L 1000 70';
  return <svg className="waveform" viewBox="0 0 1000 140" preserveAspectRatio="none" role="img"
    aria-label="Signal capturé du microphone"><path className="baseline" d="M 0 70 L 1000 70" />
    <path className="wave" d={path} /></svg>;
}

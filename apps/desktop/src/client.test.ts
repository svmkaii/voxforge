import { describe, expect, it } from 'vitest';
import { deviceSelection, formatMetric } from './client';
import { defaults, validateShortcuts } from './shortcuts';

describe('real metrics and stable device choices', () => {
  it('never renders invented missing measurements', () => {
    expect(formatMetric(null)).toBe('Non mesuré');
    expect(formatMetric(undefined)).toBe('Non mesuré');
    expect(formatMetric(NaN)).toBe('Non mesuré');
    expect(formatMetric(12.31)).toBe('12.3 ms');
  });
  it('saves identity alongside an ephemeral audio device index', () => {
    expect(deviceSelection('5', [{ id: 5, identity: 'WASAPI:Micro' }])).toEqual({ id: 5, identity: 'WASAPI:Micro' });
    expect(deviceSelection('', [])).toEqual({ id: null, identity: null });
    expect(() => deviceSelection('6', [])).toThrow('absent');
  });
});

describe('shortcut policy', () => {
  it('accepts the documented defaults', () => expect(() => validateShortcuts(defaults)).not.toThrow());
  it('rejects conflicts and system key combinations', () => {
    expect(() => validateShortcuts({ ...defaults, mute: defaults.toggle })).toThrow('même raccourci');
    expect(() => validateShortcuts({ ...defaults, toggle: 'Alt+F4' })).toThrow('Control+Shift');
    expect(() => validateShortcuts({ ...defaults, toggle: 'Win+L' })).toThrow('Control+Shift');
  });
});

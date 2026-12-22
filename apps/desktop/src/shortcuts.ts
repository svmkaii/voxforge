export const defaults = { toggle: 'Control+Shift+F9', mute: 'Control+Shift+F10', natural: 'Control+Shift+F11' };
export type Shortcuts = typeof defaults;

export function validateShortcuts(values: Shortcuts) {
  const chords = Object.values(values).map(value => value.trim().toLowerCase());
  if (new Set(chords).size !== chords.length) throw new Error('Deux actions utilisent le même raccourci.');
  for (const chord of chords) {
    if (!/^(control\+shift\+|control\+alt\+)(f([1-9]|1[0-2])|[a-z0-9])$/.test(chord)) {
      throw new Error('Utilisez Control+Shift+F9 ou une combinaison Control+Shift / Control+Alt avec une touche.');
    }
  }
}

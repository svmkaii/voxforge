import { useCallback, useEffect, useRef, useState } from 'react';
import { invoke, isTauri } from '@tauri-apps/api/core';
import {
  Activity, ArrowDownToLine, AudioLines, Check, ChevronRight, Cpu, FolderOpen,
  Headphones, LayoutDashboard, Library, Mic, MicOff, Play, Power, RefreshCw,
  Search, Settings2, ShieldCheck, SlidersHorizontal, Star, Trash2, Upload, X,
} from 'lucide-react';
import type { Device, Diagnostics, EngineReport, Profile, Status, VoiceModel } from '../../../packages/shared/types';
import { api, deviceSelection, exportVoice, formatMetric, uploadVoice } from './client';
import { DeviceSelect, Meter, Slider, Waveform } from './components';
import { defaults, type Shortcuts, validateShortcuts } from './shortcuts';

const tabs = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'library', label: 'Voice Library', icon: Library },
  { id: 'mixer', label: 'Audio Mixer', icon: SlidersHorizontal },
  { id: 'engine', label: 'AI Engine', icon: Cpu },
  { id: 'performance', label: 'Performance', icon: Activity },
  { id: 'settings', label: 'Settings', icon: Settings2 },
] as const;
type Tab = typeof tabs[number]['id'];
const initialStatus: Status = { running: false, error: null, input_db: -120, output_db: -120,
  waveform: [], backend: 'Arrêté' };

function explain(error: unknown) { return error instanceof Error ? error.message : String(error); }

export default function App() {
  const [tab, setTab] = useState<Tab>('dashboard');
  const [profile, setProfile] = useState<Profile | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [models, setModels] = useState<VoiceModel[]>([]);
  const [status, setStatus] = useState(initialStatus);
  const [serviceReady, setServiceReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [engine, setEngine] = useState<EngineReport | null>(null);
  const [nativeGpu, setNativeGpu] = useState<unknown>(null);
  const [search, setSearch] = useState('');
  const [importing, setImporting] = useState(false);
  const [deleting, setDeleting] = useState<VoiceModel | null>(null);
  const [profileNames, setProfileNames] = useState<string[]>([]);
  const [namedProfile, setNamedProfile] = useState('');
  const [loopbackInput, setLoopbackInput] = useState<number | null>(null);
  const [loopbackOutput, setLoopbackOutput] = useState<number | null>(null);
  const [history, setHistory] = useState<number[]>([]);
  const [shortcuts, setShortcuts] = useState<Shortcuts>(() => {
    try { return { ...defaults, ...JSON.parse(localStorage.getItem('voxforge-shortcuts') ?? '{}') }; }
    catch { return defaults; }
  });
  const [shortcutStatus, setShortcutStatus] = useState('Non enregistrés');
  const registered = useRef<string[]>([]);
  const shortcutInitialized = useRef(false);
  const actions = useRef<Record<string, () => void>>({});
  const busyRef = useRef(false);
  const importProfileRef = useRef<HTMLInputElement>(null);

  const act = useCallback(async (task: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true); setError(null); setMessage(null);
    try { await task(); } catch (exc) { setError(explain(exc)); }
    finally { busyRef.current = false; setBusy(false); }
  }, []);

  const refresh = useCallback(async () => {
    const result = await Promise.allSettled([
      api<Profile>('/profile'), api<Device[]>('/devices'), api<VoiceModel[]>('/models'), api<string[]>('/profiles'),
    ]);
    if (result[0].status === 'rejected') throw result[0].reason;
    setProfile(result[0].value); setServiceReady(true);
    if (result[1].status === 'fulfilled') setDevices(result[1].value);
    else setError(explain(result[1].reason));
    if (result[2].status === 'fulfilled') setModels(result[2].value);
    else throw result[2].reason;
    if (result[3].status === 'fulfilled') setProfileNames(result[3].value);
  }, []);

  useEffect(() => { void refresh().catch(exc => setError(explain(exc))); }, [refresh]);
  useEffect(() => {
    let ended = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await api<Status>('/status');
        if (!ended) {
          setStatus(next); setServiceReady(true);
          if (next.running && next.engine_roundtrip_ms != null)
            setHistory(previous => [...previous.slice(-59), next.engine_roundtrip_ms!]);
        }
      } catch (exc) {
        if (!ended) { setServiceReady(false); setError(explain(exc)); }
      }
      if (!ended) timer = setTimeout(poll, 500);
    }
    void poll();
    return () => { ended = true; clearTimeout(timer); };
  }, []);

  useEffect(() => () => {
    if (isTauri()) void import('@tauri-apps/plugin-global-shortcut').then(plugin =>
      Promise.allSettled(registered.current.map(chord => plugin.unregister(chord))));
  }, []);

  useEffect(() => {
    if (serviceReady && isTauri() && !shortcutInitialized.current) {
      shortcutInitialized.current = true;
      void act(applyShortcuts);
    }
  }, [serviceReady, act]);

  function change<K extends keyof Profile>(key: K, value: Profile[K]) {
    setProfile(previous => previous ? { ...previous, [key]: value } : null);
  }
  function selectDevice(kind: 'input' | 'output' | 'monitor', value: string) {
    const selected = deviceSelection(value, devices);
    setProfile(previous => previous ? { ...previous, [`${kind}_device`]: selected.id,
      [`${kind}_identity`]: selected.identity } : null);
  }
  function selectModel(modelId: string | null, showDashboard = false) {
    if (!profile) return;
    void act(async () => {
      const model = models.find(item => item.id === modelId);
      const selected = { ...profile, model_id: modelId, index_rate: model?.index_file ? profile.index_rate : 0 };
      await api('/profile', 'PUT', selected);
      setProfile(selected);
      if (showDashboard) setTab('dashboard');
    });
  }
  const toggle = () => void act(async () => {
    if (status.running) setStatus(await api<Status>('/audio/stop', 'POST'));
    else if (profile) setStatus(await api<Status>('/audio/start', 'POST', profile));
  });
  const mute = () => void act(async () => {
    const muted = !(status.mute ?? profile?.mute);
    if (status.running) setStatus(await api<Status>('/audio/controls', 'PATCH', { mute: muted }));
    change('mute', muted);
  });
  const natural = () => void act(async () => {
    const converted = !(status.conversion ?? profile?.conversion);
    if (status.running) setStatus(await api<Status>('/audio/controls', 'PATCH', { conversion: converted }));
    change('conversion', converted);
  });
  actions.current = { toggle, mute, natural };

  async function applyShortcuts() {
    validateShortcuts(shortcuts);
    if (!isTauri()) throw new Error('Les raccourcis globaux nécessitent la version desktop Tauri.');
    const plugin = await import('@tauri-apps/plugin-global-shortcut');
    const previous = [...registered.current];
    for (const chord of previous) await plugin.unregister(chord);
    registered.current = [];
    try {
      for (const [action, chord] of Object.entries(shortcuts)) {
        await plugin.register(chord, event => { if (event.state === 'Pressed') actions.current[action]?.(); });
        registered.current.push(chord);
      }
      localStorage.setItem('voxforge-shortcuts', JSON.stringify(shortcuts));
      setShortcutStatus('3 raccourcis enregistrés');
    } catch (exc) {
      for (const chord of registered.current) await plugin.unregister(chord);
      registered.current = [];
      setShortcutStatus('Conflit détecté — aucun raccourci actif');
      throw exc;
    }
  }

  const activeModel = models.find(model => model.id === profile?.model_id);
  const inputs = devices.filter(device => device.input_channels > 0);
  const outputs = devices.filter(device => device.output_channels > 0);
  const physicalInputs = inputs.filter(device => !device.virtual_cable);
  const cableOutputs = outputs.filter(device => device.virtual_cable);
  const cableInput = inputs.find(device => device.virtual_cable && device.host === 'Windows WASAPI');
  const locked = status.running || busy;

  async function saveText(filename: string, data: unknown) {
    const text = JSON.stringify(data, null, 2);
    if (isTauri()) {
      const { save } = await import('@tauri-apps/plugin-dialog');
      const destination = await save({ defaultPath: filename, filters: [{ name: 'JSON', extensions: ['json'] }] });
      if (destination) await invoke('save_text', { destination, text });
    } else {
      const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
      const link = document.createElement('a'); link.href = url; link.download = filename; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  }

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><AudioLines size={24} /></div>
        <div><strong>VOXFORGE <span>AI</span></strong><small>Your Voice. Reimagined.</small></div></div>
      <span className="nav-caption">WORKSPACE</span>
      <nav>{tabs.map(item => <button key={item.id} className={tab === item.id ? 'active' : ''}
        onClick={() => setTab(item.id)}><item.icon size={19} />{item.label}<ChevronRight size={14} /></button>)}</nav>
      <div className="sidebar-bottom"><ShieldCheck size={18} /><div>Local par conception<small>Vos voix restent sur votre PC.</small></div></div>
      <div className="version">VERSION 0.1 · CHAÎNE AUDIO / RVC</div>
    </aside>

    <main>
      <header><div className="breadcrumbs">WORKSPACE <ChevronRight size={12} /> {tabs.find(item => item.id === tab)?.label}</div>
        <div className="connection"><i className={serviceReady ? 'green' : ''} />{serviceReady ? 'Service local connecté' : 'Service local indisponible'}</div></header>
      <div className="page">
        <div className="page-title"><div><p className="eyebrow">YOUR VOICE. REIMAGINED.</p><h1>{tabs.find(item => item.id === tab)?.label}</h1>
          <p>{tab === 'dashboard' ? 'Une nouvelle voix. Le même vous.' : 'Votre audio, vos modèles, votre ordinateur.'}</p></div>
          <button className="button secondary" disabled={busy || status.running} onClick={() => void act(refresh)}><RefreshCw size={15} /> Actualiser</button></div>
        {(error || status.error) && <div className="notice error" role="alert"><span>{error || status.error}</span>
          {error && <button aria-label="Fermer le message" onClick={() => setError(null)}><X size={16} /></button>}</div>}
        {message && <div className="notice success" role="status"><Check size={17} />{message}<button aria-label="Fermer" onClick={() => setMessage(null)}><X size={16} /></button></div>}
        {!profile && <div className="panel empty"><Cpu size={32} /><h2>Connexion au service audio</h2>
          <p>Lancez le script de démarrage Windows ou le service Python avec l’interface compilée.</p>
          <button className="button" disabled={busy} onClick={() => void act(refresh)}>Réessayer la connexion</button></div>}

        {profile && tab === 'dashboard' && <>
          <div className="dashboard-grid">
            <section className="panel live-panel"><div className="section-top"><span className="eyebrow"><i className={status.running ? 'live-dot' : 'idle-dot'} /> LIVE CONVERSION</span>
              <span className="badge">{status.running ? (status.conversion ? 'IA active' : 'Voix naturelle') : 'En attente'}</span></div>
              <div className="voice-orb"><AudioLines size={52} /></div><h2>{activeModel?.name ?? 'Choisissez votre voix'}</h2>
              <p>{activeModel?.synthetic_label ?? 'Importez un modèle RVC autorisé pour transformer votre voix.'}</p>
              <Waveform samples={status.waveform} />
              <button className={'button start-button ' + (status.running ? 'stop' : '')} disabled={busy || !serviceReady} onClick={toggle}>
                <Power size={19} />{busy ? 'Opération en cours…' : status.running ? 'Arrêter le flux' : profile.conversion ? 'Activer la transformation' : 'Démarrer en voix naturelle'}</button>
              <div className="live-controls"><button onClick={mute} disabled={busy} className={status.mute || profile.mute ? 'selected' : ''}>
                {status.mute || profile.mute ? <MicOff size={16} /> : <Mic size={16} />} {status.mute || profile.mute ? 'Micro coupé' : 'Couper le micro'}</button>
                <button onClick={natural} disabled={busy}><AudioLines size={16} />{(status.running ? status.conversion : profile.conversion) ? 'Passer en voix naturelle' : 'Passer en conversion IA'}</button></div>
            </section>
            <section className="panel signal-panel"><div className="section-top"><h2>Signal chain</h2><Mic size={18} /></div>
              <DeviceSelect label="01 · MICROPHONE PHYSIQUE" value={profile.input_device} items={physicalInputs}
                onChange={value => selectDevice('input', value)} disabled={locked} />
              <div className="chain-link" />
              <label className="field"><span>02 · MODÈLE VOCAL</span><select disabled={locked} value={profile.model_id ?? ''}
                onChange={e => selectModel(e.target.value || null)}><option value="">Aucun modèle sélectionné</option>
                {models.map(model => <option key={model.id} value={model.id}>{model.name} · {model.format.toUpperCase()}</option>)}</select></label>
              {activeModel?.format === 'pth' && <p className="small-note">Sur Radeon / DirectML, le modèle .pth est préparé automatiquement au premier lancement. Patientez pendant cette préparation ; les lancements suivants utilisent la copie optimisée.</p>}
              <div className="chain-link" />
              <DeviceSelect label="03 · SORTIE VERS DISCORD" value={profile.output_device} items={outputs}
                onChange={value => selectDevice('output', value)} disabled={locked} />
              {!cableOutputs.length && <p className="small-note">VB-CABLE non détecté. Installez le pilote officiel puis actualisez les périphériques.</p>}
              <div className="signal-meters"><Meter value={status.input_db} label="Entrée microphone" /><Meter value={status.output_db} label="Sortie traitée" /></div>
              <button className="text-button" onClick={() => setTab('mixer')}>Configurer le monitoring <ChevronRight size={14} /></button>
            </section>
          </div>
          <div className="stats-grid">
            <Stat label="ALLER-RETOUR MOTEUR" value={formatMetric(status.engine_roundtrip_ms)} detail="Transport local + traitement moteur" />
            <Stat label="CPU DU SERVICE" value={formatMetric(status.process_cpu_percent, '%')} detail="100 % correspond à un cœur CPU" />
            <Stat label="BACKEND RVC" value={status.backend} detail="Fourni par le moteur pendant le flux" />
            <Stat label="LATENCE TOTALE" value={formatMetric(status.total_loopback_ms)} detail="Nécessite une mesure réelle de bout en bout" />
          </div>
          <section className="panel discord-guide"><div className="guide-icon"><Headphones size={25} /></div><div><h3>Routage vers Discord</h3>
            <p>Dans VOXFORGE : sortie <b>CABLE Input</b>. Dans Discord : entrée <b>{cableInput?.name ?? 'CABLE Output'}</b>, sortie <b>votre casque</b>.</p>
            <p className="small-note">{cableInput ? 'Entrée virtuelle détectée. Activez la transformation pour lui envoyer votre voix.' : 'Installez le pilote VB-CABLE officiel puis redémarrez VOXFORGE pour créer l’entrée virtuelle.'}</p></div>
            <button className="button secondary" onClick={() => setTab('performance')}>Diagnostics <ChevronRight size={15} /></button></section>
        </>}

        {profile && tab === 'library' && <>
          <div className="toolbar"><label className="search"><Search size={17} /><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Rechercher une voix ou une catégorie…" /></label>
            <button className="button" disabled={locked} onClick={() => setImporting(true)}><Upload size={16} /> Importer un modèle</button></div>
          {!models.length && <section className="panel empty"><Library size={38} /><h2>Votre bibliothèque commence ici</h2>
            <p>Importez un modèle RVC ONNX compatible w-okada, ou un checkpoint .pth de confiance. Aucun modèle n’est inclus.</p>
            <button className="button secondary" disabled={locked} onClick={() => setImporting(true)}>Choisir un modèle autorisé</button></section>}
          <div className="voice-grid">{models.filter(model => `${model.name} ${model.category}`.toLowerCase().includes(search.toLowerCase())).map(model =>
            <section className={'panel voice-card ' + (model.id === profile.model_id ? 'current' : '')} key={model.id}>
              <div className="section-top"><div className="model-avatar"><AudioLines size={27} /></div>
                <button className="icon-button" aria-label={model.favorite ? 'Retirer des favoris' : 'Ajouter aux favoris'} onClick={() => void act(async () => {
                  await api('/models/' + model.id, 'PATCH', { favorite: !model.favorite }); await refresh();
                })}><Star size={18} fill={model.favorite ? 'currentColor' : 'none'} /></button></div>
              <input className="model-name" defaultValue={model.name} aria-label="Nom du modèle" key={model.name}
                onBlur={e => { if (e.target.value.trim() && e.target.value !== model.name) void act(async () => {
                  await api('/models/' + model.id, 'PATCH', { name: e.target.value.trim() }); await refresh();
                }); }} />
              <div className="model-badges"><span className="badge">{model.format.toUpperCase()}</span><span className="badge">{model.category}</span></div>
              <p className="small-note">{model.synthetic_label} · {(model.size / 1024 ** 2).toFixed(1)} Mo</p>
              <dl><dt>Validation</dt><dd>{model.validation.replaceAll('_', ' ')}</dd><dt>Provenance</dt><dd>{model.provenance}</dd>
                <dt>Intégrité</dt><dd title={model.sha256}>SHA-256 · {model.sha256.slice(0, 12)}…</dd></dl>
              <div className="card-actions"><button className="button secondary" disabled={locked} onClick={() => selectModel(model.id, true)}>
                {profile.model_id === model.id ? <Check size={14} /> : <Play size={14} />} Sélectionner</button>
                <button className="icon-button" aria-label="Exporter le modèle" onClick={() => void act(() => exportVoice(model.id))}><ArrowDownToLine size={17} /></button>
                <button className="icon-button" aria-label="Supprimer le modèle local" disabled={locked} onClick={() => setDeleting(model)}><Trash2 size={17} /></button></div>
            </section>)}</div>
        </>}

        {profile && tab === 'mixer' && <div className="two-columns"><section className="panel form-panel"><h2>Périphériques & monitoring</h2>
          <DeviceSelect label="Microphone physique" value={profile.input_device} items={physicalInputs} onChange={v => selectDevice('input', v)} disabled={locked} />
          <DeviceSelect label="Sortie traitée / CABLE Input" value={profile.output_device} items={outputs} onChange={v => selectDevice('output', v)} disabled={locked} />
          <DeviceSelect label="Casque de monitoring" value={profile.monitor_device} items={outputs.filter(item => !item.virtual_cable)} onChange={v => selectDevice('monitor', v)} disabled={locked} />
          <label className="toggle"><input type="checkbox" disabled={locked} checked={profile.monitoring} onChange={e => change('monitoring', e.target.checked)} /> Écouter la sortie dans mon casque</label>
          <p className="small-note">Backend WASAPI partagé sous Windows. Le monitoring utilise un flux distinct du câble virtuel. Utilisez un casque pour éviter le larsen.</p>
          <button className="button secondary" disabled={locked} onClick={() => void act(async () => { await api('/profile', 'PUT', profile); setMessage('Périphériques et niveaux enregistrés.'); })}>Enregistrer les réglages</button>
        </section><section className="panel form-panel"><h2>Niveaux & protection</h2>
          <Meter value={status.input_db} label="Microphone" /><Meter value={status.output_db} label="Sortie" />
          <Slider label="Gain d’entrée" hint="Appliqué avant la conversion IA." value={profile.input_gain_db} min={-30} max={18} unit="dB" disabled={locked} onChange={v => change('input_gain_db', v)} />
          <Slider label="Gain de sortie" hint="Appliqué après la stabilisation du volume, avant le limiteur progressif." value={profile.output_gain_db} min={-30} max={12} unit="dB" disabled={locked} onChange={v => change('output_gain_db', v)} />
          <Slider label="Seuil de silence" hint="Fermeture progressive avec maintien des fins de mots ; ce n’est pas une réduction de bruit IA." value={profile.gate_db} min={-90} max={-20} unit="dBFS" disabled={locked} onChange={v => change('gate_db', v)} />
          <label className="toggle"><input type="checkbox" disabled={locked} checked={profile.voice_leveling} onChange={e => change('voice_leveling', e.target.checked)} /> Stabiliser le volume de la voix IA</label>
          <p className="small-note">Corrige progressivement les écarts de niveau du modèle, sans changer le pitch ni amplifier les pauses. Correction active : {formatMetric(status.voice_gain_db, 'dB')}.</p>
          <p className="small-note">Échantillons limités pendant le flux : {status.clipped_samples ?? 0}</p>
          <button className="text-button" disabled={locked} onClick={() => setProfile({ ...profile, input_gain_db: 0, output_gain_db: 0, gate_db: -60 })}>Réinitialiser les niveaux</button>
        </section></div>}

        {profile && tab === 'engine' && <div className="two-columns"><section className="panel form-panel"><h2>Moteur RVC local</h2>
          <p>Le moteur démarre et se ferme avec VOXFORGE. Le modèle sélectionné est chargé automatiquement au démarrage du flux.</p>
          {status.engine_runtime && <p role="status">Moteur : {status.engine_runtime.state}{status.engine_runtime.error ? ` · ${status.engine_runtime.error}` : ''}</p>}
          <label className="field"><span>Adresse du moteur</span><input value={profile.engine_url} disabled={locked} onChange={e => change('engine_url', e.target.value)} /></label>
          <label className="field"><span>Transport audio</span><select value={profile.transport} disabled={locked} onChange={e => change('transport', e.target.value as Profile['transport'])}>
            <option value="socketio">Socket.IO · PCM binaire persistant</option><option value="http">HTTP · diagnostic / compatibilité</option></select></label>
          <label className="field"><span>Périphérique d’inférence</span><select value={profile.gpu_id} disabled={locked} onChange={e => change('gpu_id', Number(e.target.value))}>
            <option value={-1}>CPU · repli explicite</option>{Array.from({ length: 4 }, (_, index) => <option key={index} value={index}>Adaptateur {index} · à vérifier dans le moteur</option>)}</select></label>
          <label className="toggle"><input type="checkbox" checked={profile.require_directml} disabled={locked} onChange={e => change('require_directml', e.target.checked)} /> Exiger DirectML pour la session RVC</label>
          <p className="small-note">Les modèles .pth sont exportés automatiquement en ONNX pour DirectML et Radeon. Le fichier original reste dans votre bibliothèque. Cette option refuse un repli CPU de la session RVC.</p>
          <div className="button-row"><button className="button secondary" disabled={locked} onClick={() => void act(async () => {
            setEngine(await api<EngineReport>('/engine/probe', 'POST', profile)); setMessage('Protocole du moteur vérifié.');
          })}>Vérifier la connexion</button><button className="button" disabled={locked || !profile.model_id} onClick={() => void act(async () => {
            setEngine(await api<EngineReport>('/engine/load', 'POST', profile)); await refresh(); setMessage('Modèle chargé. Qualité vocale et temps réel restent à tester.');
          })}>Charger le modèle</button></div>
          {engine && <div className="engine-report"><span className="badge">{engine.backend}</span><p>{engine.initialized ? 'Pipeline initialisé' : 'Aucun pipeline initialisé'}</p>
            <pre>{JSON.stringify(engine.components, null, 2)}</pre></div>}
          {isTauri() && <button className="button secondary" disabled={locked || !profile.model_id} onClick={() => void act(async () => {
            const { open, save } = await import('@tauri-apps/plugin-dialog');
            const source = await open({ multiple: false, filters: [{ name: 'Extrait audio (60 s maximum)', extensions: ['wav', 'flac'] }] });
            if (typeof source !== 'string') return;
            const destination = await save({ defaultPath: 'voxforge-voix-synthetique.wav', filters: [{ name: 'WAV', extensions: ['wav'] }] });
            if (!destination) return;
            const result = await api<{ backend: string; mean_roundtrip_ms: number }>('/engine/convert-file', 'POST', { source, destination, profile });
            setMessage(`Fichier converti avec ${result.backend}. Moyenne moteur : ${result.mean_roundtrip_ms.toFixed(1)} ms. Écoutez le WAV pour évaluer la voix.`);
          })}>Tester la voix sur un fichier WAV / FLAC</button>}
        </section><section className="panel form-panel"><h2>Réglages du modèle</h2>
          <Slider label="Pitch" hint="Décalage F0 appliqué par le moteur RVC." value={profile.pitch} min={-24} max={24} unit="demi-tons" disabled={locked} onChange={v => change('pitch', v)} />
          <Slider label="Taux d’index" hint="Nécessite l’index .index correspondant au modèle." value={profile.index_rate} min={0} max={1} step={0.05} disabled={locked} onChange={v => change('index_rate', v)} />
          <Slider label="Protection des transitoires" hint="Paramètre protect du moteur RVC ; 0,5 désactive la protection." value={profile.protect} min={0} max={0.5} step={0.05} disabled={locked} onChange={v => change('protect', v)} />
          <label className="field"><span>Extraction F0</span><select value={profile.f0} disabled={locked} onChange={e => change('f0', e.target.value as Profile['f0'])}>
            <option value="rmvpe_onnx">RMVPE ONNX · poids requis dans le moteur</option><option value="harvest">Harvest · CPU</option><option value="dio">DIO · CPU</option></select></label>
          <label className="field"><span>Contexte moteur (échantillons à la fréquence d’entrée)</span><input type="number" min={1024} max={65536} step={1024} disabled={locked} value={profile.context_frames} onChange={e => change('context_frames', Number(e.target.value))} /></label>
          <button className="button secondary" disabled={locked} onClick={() => void act(async () => { await api('/profile', 'PUT', profile); setMessage('Réglages du moteur enregistrés.'); })}>Enregistrer le profil</button>
        </section></div>}

        {profile && tab === 'performance' && <>
          <div className="stats-grid"><Stat label="TAMPON" value={formatMetric(status.buffer_ms)} detail="Durée d’un bloc audio" />
            <Stat label="PRÉTRAITEMENT" value={formatMetric(status.preprocess_ms)} detail="Mesuré dans le service" />
            <Stat label="TRAITEMENT MOTEUR" value={formatMetric(status.engine_main_ms)} detail="Durée rapportée par w-okada" />
            <Stat label="CALLBACK → SORTIE" value={formatMetric(status.callback_to_output_ms)} detail="Mesure interne ; exclut les tampons matériels" /></div>
          <div className="two-columns"><section className="panel form-panel"><h2>Historique du moteur</h2>
            <LatencyGraph samples={history} /><p className="small-note">Derniers relevés d’aller-retour, actualisés toutes les 500 ms. Aucun point avant un traitement réel.</p>
            <dl><dt>Capture (pilote)</dt><dd>{formatMetric(status.capture_reported_ms)}</dd><dt>Restitution (pilote)</dt><dd>{formatMetric(status.playback_reported_ms)}</dd>
              <dt>Sous-alimentations</dt><dd>{status.output_underruns ?? 0}</dd><dt>Blocs capture perdus</dt><dd>{status.capture_dropped ?? 0}</dd>
              <dt>Blocs sortie perdus</dt><dd>{status.output_dropped ?? 0}</dd><dt>Blocs traités</dt><dd>{status.processed_blocks ?? 0}</dd>
              <dt>Utilisation GPU / VRAM</dt><dd>Non mesurée</dd><dt>Total IA → Discord</dt><dd>Non mesuré</dd></dl>
          </section><section className="panel form-panel"><h2>Diagnostic système</h2><p>Interroge les périphériques, ONNX Runtime, le pilote GPU et le stockage local.</p>
            <button className="button secondary" disabled={busy} onClick={() => void act(async () => {
              setDiagnostics(await api<Diagnostics>('/diagnostics'));
              if (isTauri()) setNativeGpu(await invoke('native_gpu_info'));
            })}><Cpu size={16} /> Analyser cet ordinateur</button>
            {diagnostics && <><dl><dt>Système</dt><dd>{diagnostics.system} {diagnostics.release}</dd><dt>Python</dt><dd>{diagnostics.python}</dd>
              <dt>ONNX Runtime</dt><dd>{diagnostics.onnxruntime}</dd><dt>Fournisseurs disponibles</dt><dd>{diagnostics.available_providers.join(', ')}</dd>
              <dt>GPU Windows</dt><dd>{diagnostics.gpu.adapters.map(gpu => `${gpu.Name} (${gpu.DriverVersion})`).join(', ') || 'Non détecté sur cet hôte'}</dd>
              <dt>VB-CABLE</dt><dd>{diagnostics.virtual_cable_found ? 'Périphériques détectés' : 'Absent'}</dd><dt>Espace libre</dt><dd>{(diagnostics.free_disk_bytes / 1024 ** 3).toFixed(1)} Go</dd></dl>
              {diagnostics.audio_error && <p className="small-note">{diagnostics.audio_error}</p>}
              {nativeGpu != null && <div className="engine-report"><h3>Adaptateurs DXGI · VRAM dédiée / DirectX 12</h3><pre>{JSON.stringify(nativeGpu, null, 2)}</pre></div>}
              <div className="button-row">{diagnostics.available_providers.filter(provider => ['CPUExecutionProvider', 'DmlExecutionProvider'].includes(provider)).map(provider =>
                <button key={provider} className="button secondary" disabled={locked} onClick={() => void act(async () => {
                  const result = await api<{ scope: string }>('/diagnostics/onnx', 'POST', { provider, gpu_id: Math.max(0, profile.gpu_id) }); setMessage(result.scope);
                })}>Tester {provider === 'CPUExecutionProvider' ? 'CPU' : 'DirectML'} (opération ONNX)</button>)}</div>
              <button className="text-button" onClick={() => void act(() => saveText('voxforge-diagnostic.json', diagnostics))}>Exporter le diagnostic</button>
            </>}
          </section></div>
          <section className="panel form-panel"><h2>Mesure de boucle VB-CABLE</h2><p>Ce test émet un bref signal dans le câble virtuel. Il mesure le routage matériel sans IA ; il ne mesure pas Discord.</p>
            <div className="two-columns compact"><DeviceSelect label="Capture · CABLE Output" value={loopbackInput} items={inputs.filter(item => item.virtual_cable)} onChange={v => setLoopbackInput(v === '' ? null : Number(v))} disabled={locked} />
              <DeviceSelect label="Restitution · CABLE Input" value={loopbackOutput} items={cableOutputs} onChange={v => setLoopbackOutput(v === '' ? null : Number(v))} disabled={locked} /></div>
            <button className="button secondary" disabled={locked || loopbackInput === null || loopbackOutput === null} onClick={() => void act(async () => {
              const result = await api<{ routing_loopback_ms: number; scope: string }>('/diagnostics/loopback', 'POST', { capture_device: loopbackInput, output_device: loopbackOutput });
              setMessage(`Boucle mesurée : ${result.routing_loopback_ms.toFixed(1)} ms. ${result.scope}`);
            })}>Émettre le signal et mesurer</button>
          </section>
        </>}

        {profile && tab === 'settings' && <div className="two-columns"><section className="panel form-panel"><h2>Audio & profils</h2>
          <label className="field"><span>Fréquence de travail</span><select value={profile.sample_rate} disabled={locked} onChange={e => change('sample_rate', Number(e.target.value) as Profile['sample_rate'])}><option value={48000}>48 000 Hz</option><option value={24000}>24 000 Hz</option></select></label>
          <label className="field"><span>Taille du bloc</span><select value={profile.block_frames} disabled={locked} onChange={e => change('block_frames', Number(e.target.value))}>
            {[512, 1024, 2048, 3072, 4096, 6144, 8192].map(frames => <option key={frames} value={frames}>{frames} échantillons · {(frames / profile.sample_rate * 1000).toFixed(1)} ms</option>)}</select></label>
          <p className="small-note">Un petit bloc réduit le délai si le moteur le traite assez vite. La capture Windows utilise de petits tampons indépendants de cette taille.</p>
          <label className="field"><span>Réserve de lecture</span><select value={profile.playback_buffer_blocks} disabled={locked} onChange={e => change('playback_buffer_blocks', Number(e.target.value))}>{[1, 2, 3].map(count => <option key={count} value={count}>{count} bloc(s) · {(count * profile.block_frames / profile.sample_rate * 1000).toFixed(0)} ms</option>)}</select></label>
          <label className="field"><span>Capacité des files</span><select value={profile.queue_blocks} disabled={locked} onChange={e => change('queue_blocks', Number(e.target.value))}>{[1, 2, 3, 4].map(count => <option key={count} value={count}>{count} bloc(s)</option>)}</select></label>
          <button className="button" disabled={locked} onClick={() => void act(async () => { await api('/profile', 'PUT', profile); setMessage('Profil par défaut enregistré.'); })}>Enregistrer</button>
          <div className="divider" /><label className="field"><span>Nom du profil</span><input value={namedProfile} onChange={e => setNamedProfile(e.target.value)} placeholder="Discord · équilibré" /></label>
          <button className="button secondary" disabled={busy || !namedProfile.trim()} onClick={() => void act(async () => { await api('/profiles/' + encodeURIComponent(namedProfile.trim()), 'PUT', profile); await refresh(); setMessage('Profil nommé enregistré.'); })}>Dupliquer dans ce profil</button>
          <label className="field"><span>Charger un profil</span><select defaultValue="" disabled={locked} onChange={e => { if (e.target.value) void act(async () => setProfile(await api<Profile>('/profiles/' + encodeURIComponent(e.target.value)))); }}><option value="">Choisir un profil enregistré</option>{profileNames.map(name => <option key={name}>{name}</option>)}</select></label>
          <div className="button-row"><button className="button secondary" onClick={() => void act(() => saveText('voxforge-profil.json', profile))}>Exporter JSON</button><button className="button secondary" disabled={locked} onClick={() => importProfileRef.current?.click()}>Importer JSON</button></div>
          <input ref={importProfileRef} type="file" accept=".json" hidden onChange={e => { const file = e.target.files?.[0]; if (file) void act(async () => {
            const value: unknown = JSON.parse(await file.text()); setProfile(await api<Profile>('/profile', 'PUT', value)); setMessage('Profil importé et validé.');
          }); e.target.value = ''; }} />
        </section><section className="panel form-panel"><h2>Raccourcis globaux</h2>
          <p>Disponibles dans la version desktop, y compris lorsque la fenêtre est minimisée. Un conflit empêche l’enregistrement.</p>
          {([['toggle', 'Démarrer / arrêter le flux'], ['mute', 'Couper / rétablir le micro'], ['natural', 'Voix naturelle / IA']] as const).map(([key, label]) =>
            <label className="field" key={key}><span>{label}</span><input value={shortcuts[key]} onChange={e => setShortcuts({ ...shortcuts, [key]: e.target.value })} /></label>)}
          <button className="button secondary" disabled={busy} onClick={() => void act(applyShortcuts)}>Enregistrer les raccourcis</button>
          <p className="small-note">{shortcutStatus}</p><div className="divider" /><h2>Confidentialité</h2>
          <p>Pas de compte, pas de serveur distant, pas de télémétrie audio. Le moteur est limité à une adresse locale.</p>
          <p className="small-note">Les modèles et profils restent dans le dossier de données VOXFORGE AI. Aucun modèle ni pilote n’est téléchargé automatiquement.</p>
          <h3>Cette version</h3><p className="small-note">Voice Studio, entraînement et soundboard ne sont pas encore implémentés. La chaîne RVC et les tests Windows passent avant ces modules.</p>
        </section></div>}
      </div>
    </main>
    {importing && <ImportDialog close={() => setImporting(false)} done={async () => { setImporting(false); await refresh(); }} />}
    {deleting && <div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-label="Supprimer le modèle">
      <h2>Supprimer {deleting.name} ?</h2><p>La copie conservée par VOXFORGE sera supprimée. Votre fichier d’origine reste intact.</p>
      <div className="button-row"><button className="button secondary" onClick={() => setDeleting(null)}>Annuler</button><button className="button danger" disabled={busy} onClick={() => void act(async () => { await api('/models/' + deleting.id, 'DELETE'); setDeleting(null); await refresh(); })}>Supprimer la copie locale</button></div>
    </section></div>}
  </div>;
}

function Stat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <section className="panel stat"><span>{label}</span><strong>{value}</strong><small>{detail}</small></section>;
}

function LatencyGraph({ samples }: { samples: number[] }) {
  if (!samples.length) return <div className="graph-empty">L’historique apparaîtra pendant une conversion réelle.</div>;
  const max = Math.max(1, ...samples);
  const points = samples.map((value, index) => `${index / Math.max(1, samples.length - 1) * 600},${150 - value / max * 130}`).join(' ');
  return <><svg className="latency-graph" viewBox="0 0 600 170" role="img" aria-label="Durées réelles aller-retour du moteur"><polyline points={points} /></svg><p className="small-note">Maximum affiché : {max.toFixed(1)} ms</p></>;
}

function ImportDialog({ close, done }: { close: () => void; done: () => Promise<void> }) {
  const [path, setPath] = useState(''); const [index, setIndex] = useState('');
  const [file, setFile] = useState<File | null>(null); const [name, setName] = useState('');
  const [provenance, setProvenance] = useState(''); const [authorized, setAuthorized] = useState(false);
  const [trusted, setTrusted] = useState(false); const [category, setCategory] = useState('Personnelle');
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  async function choose(isIndex = false) {
    try {
      const { open } = await import('@tauri-apps/plugin-dialog');
      const selected = await open({ multiple: false, filters: [{ name: isIndex ? 'Index RVC' : 'Modèle RVC', extensions: isIndex ? ['index'] : ['onnx', 'pth'] }] });
      if (typeof selected === 'string') { if (isIndex) setIndex(selected); else { setPath(selected); setName(selected.split(/[\\/]/).pop()?.replace(/\.(onnx|pth)$/i, '') ?? ''); } }
    } catch (exc) { setError(explain(exc)); }
  }
  async function submit() {
    setBusy(true); setError('');
    try {
      if (isTauri()) await api('/models/import', 'POST', { path, index_path: index || null, name, provenance, authorized, trusted_pth: trusted, category });
      else if (file) await uploadVoice(file, { name, provenance, authorized: String(authorized), trusted_pth: String(trusted), category });
      await done();
    } catch (exc) { setError(explain(exc)); } finally { setBusy(false); }
  }
  return <div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-label="Importer un modèle RVC">
    <div className="section-top"><h2>Une nouvelle voix</h2><button className="icon-button" aria-label="Fermer" disabled={busy} onClick={close}><X size={20} /></button></div>
    <p>Import local. Le format ONNX doit correspondre au contrat RVC w-okada avec F0 et métadonnées.</p>
    {isTauri() ? <><button className="file-picker" disabled={busy} onClick={() => void choose()}><FolderOpen size={20} />{path || 'Choisir un modèle .onnx ou .pth'}</button>
      <button className="text-button" disabled={busy} onClick={() => void choose(true)}>{index || 'Ajouter l’index .index correspondant (facultatif)'}</button></>
      : <label className="file-picker"><Upload size={20} />Choisir un modèle<input type="file" accept=".onnx,.pth" disabled={busy} onChange={e => { const selected = e.target.files?.[0] ?? null; setFile(selected); setName(selected?.name.replace(/\.(onnx|pth)$/i, '') ?? ''); }} /></label>}
    <label className="field"><span>Nom de la voix</span><input value={name} disabled={busy} onChange={e => setName(e.target.value)} /></label>
    <label className="field"><span>Provenance et autorisation</span><textarea value={provenance} disabled={busy} onChange={e => setProvenance(e.target.value)} placeholder="Voix personnelle, enregistrements autorisés ; licence et source du modèle…" /></label>
    <label className="field"><span>Catégorie</span><select value={category} disabled={busy} onChange={e => setCategory(e.target.value)}>{['Personnelle', 'Fictive', 'Personnage', 'Parodie', 'Autorisée'].map(item => <option key={item}>{item}</option>)}</select></label>
    <label className="toggle"><input type="checkbox" checked={authorized} disabled={busy} onChange={e => setAuthorized(e.target.checked)} /> Je possède les droits nécessaires à cette utilisation.</label>
    {(path.toLowerCase().endsWith('.pth') || file?.name.toLowerCase().endsWith('.pth')) && <label className="toggle"><input type="checkbox" checked={trusted} disabled={busy} onChange={e => setTrusted(e.target.checked)} /> La source du .pth est de confiance ; le moteur peut exécuter du code en le chargeant.</label>}
    {error && <div className="notice error" role="alert">{error}</div>}
    <button className="button" disabled={busy || !authorized || !provenance.trim() || (!path && !file)} onClick={() => void submit()}>{busy ? 'Validation du modèle…' : 'Valider et importer'}</button>
  </section></div>;
}

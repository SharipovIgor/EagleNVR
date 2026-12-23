/* Eagle browser display and audio helpers. No network or camera commands. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.EagleDisplay = factory();
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const clamp = (v, lo, hi, fallback) => typeof v === "number" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : fallback;
  const defaultDoc = typeof document !== "undefined" ? document : null;
  class Tour {
    constructor({apply, restore = () => {}, onState = () => {}, document = defaultDoc, clock = globalThis} = {}) {
      if (typeof apply !== "function") throw new TypeError("Tour apply callback required");
      this.apply = apply; this.restore = restore; this.onState = onState;
      this.document = document; this.clock = clock; this.reasons = new Set();
      this.timer = null; this.interactionTimer = null; this.active = false;
      this.generation = 0; this.index = 0; this.pages = [];
      this.visibilityHandler = () => this.document.hidden ? this.pause("hidden") : this.resume("hidden");
      if (document) document.addEventListener("visibilitychange", this.visibilityHandler);
    }
    state() {
      return {active: this.active, paused: this.active && !!this.reasons.size, reasons: [...this.reasons],
        index: this.index, total: this.pages.length};
    }
    emit() { this.onState(this.state()); }
    clearTimer() {
      if (this.timer !== null) this.clock.clearTimeout(this.timer);
      this.timer = null;
    }
    start({cameras, size = 1, dwellSeconds = 10, layout = null, current = null} = {}) {
      // Eligibility is provided by the caller and refreshed on configuration change.
      if (!Array.isArray(cameras)) throw new TypeError("Tour requires a list of enabled camera IDs");
      if (![1, 4, 6, 9, 16, 64].includes(size)) throw new RangeError("Unsupported tour layout");
      const ids = [...new Set(cameras.filter(x => (typeof x === "string" && x.length > 0) ||
        (typeof x === "number" && Number.isInteger(x))))];
      if (!ids.length) throw new RangeError("No enabled cameras");
      this.stop({restore: false});
      this.original = current; this.size = size; this.layout = layout;
      this.dwell = clamp(dwellSeconds, 5, 120, 10) * 1000;
      this.pages = [];
      for (let i = 0; i < ids.length; i += size) this.pages.push(ids.slice(i, i + size));
      this.index = 0; this.active = true; this.initialPending = true;
      if (this.document && this.document.hidden) this.reasons.add("hidden");
      this.emit(); if (!this.reasons.size) this.show();
      return this.state();
    }
    show() {
      if (!this.active || this.reasons.size) return;
      const generation = this.generation;
      this.initialPending = false;
      // The existing Monitor renderer owns and disposes streams. Never open another connection here.
      this.applying = true;
      let result;
      try { result = this.apply({cameras: [...this.pages[this.index]], size: this.size,
        layout: this.layout, index: this.index, total: this.pages.length}); }
      catch (_) { this.applying = false; this.stop(); return; }
      const complete = () => {
        if (generation !== this.generation) return;
        this.applying = false; this.emit(); this.schedule();
      };
      // Synchronous rendering schedules immediately; asynchronous rendering waits until settled.
      if (result && typeof result.then === "function") Promise.resolve(result).then(complete, () => {
        if (generation === this.generation) { this.applying = false; this.stop(); }
      });
      else complete();
    }
    schedule() {
      this.clearTimer();
      if (!this.active || this.reasons.size || this.applying || this.pages.length < 2) return;
      this.timer = this.clock.setTimeout(() => {
        this.timer = null;
        if (!this.active || this.reasons.size) return;
        this.index = (this.index + 1) % this.pages.length; this.show();
      }, this.dwell);
    }
    pause(reason = "manual") {
      if (!this.active) return;
      this.reasons.add(reason); this.clearTimer(); this.emit();
    }
    resume(reason = "manual") {
      if (!this.active) return;
      this.reasons.delete(reason); this.emit();
      if (!this.reasons.size) {
        if (this.initialPending) this.show();
        else this.schedule();
      }
    }
    interaction() {
      if (!this.active) return;
      this.pause("interaction");
      if (this.interactionTimer !== null) this.clock.clearTimeout(this.interactionTimer);
      this.interactionTimer = this.clock.setTimeout(() => {
        this.interactionTimer = null; this.resume("interaction");
      }, 30000);
    }
    stop({restore = true} = {}) {
      const wasActive = this.active; const original = this.original;
      this.active = false; this.generation++;
      this.clearTimer();
      if (this.interactionTimer !== null) this.clock.clearTimeout(this.interactionTimer);
      this.interactionTimer = null; this.applying = false; this.initialPending = false;
      this.reasons.clear(); this.pages = []; this.index = 0;
      if (wasActive && restore) this.restore(original);
      if (wasActive) this.emit();
    }
    dispose() {
      this.stop();
      if (this.document) this.document.removeEventListener("visibilitychange", this.visibilityHandler);
    }
  }
  const TONES = [
    {id:"chime",label:"Chime",notes:[[700,0,.26]]},
    {id:"double",label:"Double chime",notes:[[660,0,.18],[880,.21,.22]]},
    {id:"bell",label:"Bell",notes:[[880,0,.36],[1320,0,.22]]},
    {id:"pulse",label:"Alert pulse",notes:[[540,0,.11],[740,.15,.11],[540,.30,.11]]}
  ];
  const AUDIO_DEFAULTS = {muted: true, volume: .7, alarmEnabled: false, alarmTone:"chime"};
  class Audio {
    constructor({storage, storageKey = "eagle.display.audio.v1", AudioContext, now = () => Date.now()} = {}) {
      if (storage === undefined) {
        try { storage = globalThis.localStorage; } catch (_) { storage = null; }
      }
      this.storage = storage; this.storageKey = storageKey; this.now = now;
      this.Context = AudioContext || globalThis.AudioContext || globalThis.webkitAudioContext;
      this._settings = {...AUDIO_DEFAULTS}; this.lastAlarm = -Infinity; this.previewVoices = [];
      try { this._merge(JSON.parse(storage.getItem(storageKey))); } catch (_) {}
    }
    _merge(patch) {
      if (!patch || typeof patch !== "object") return;
      if (typeof patch.muted === "boolean") this._settings.muted = patch.muted;
      if (typeof patch.alarmEnabled === "boolean") this._settings.alarmEnabled = patch.alarmEnabled;
      if (TONES.some(t=>t.id===patch.alarmTone)) this._settings.alarmTone=patch.alarmTone;
      this._settings.volume = clamp(patch.volume, 0, 1, this._settings.volume);
    }
    get settings() { return {...this._settings}; }
    set(patch) {
      this._merge(patch);
      try { this.storage.setItem(this.storageKey, JSON.stringify(this._settings)); } catch (_) {}
      return this.settings;
    }
    apply(media, {selected = false} = {}) {
      if (!media) return;
      media.volume = this._settings.volume;
      media.muted = !selected || this._settings.muted;
    }
    // Call only from the explicit alarm sound toggle/test button gesture.
    async unlockAlarm({preview=false}={}) {
      if ((!preview&&!this._settings.alarmEnabled) || !this.Context) return false;
      try {
        if (!this.context || this.context.state === "closed") this.context = new this.Context();
        if (this.context.state !== "running") await this.context.resume();
        return this.context.state === "running";
      } catch (_) { return false; }
    }
    _playTone(preview=false) {
      const c=this.context;if(this._settings.volume===0||!c||c.state!=="running")return false;
      if(preview){for(const old of this.previewVoices){try{old.stop()}catch{}}this.previewVoices=[]}
      const tune=TONES.find(x=>x.id===this._settings.alarmTone)||TONES[0];
      try {
        for(const [frequency,offset,duration] of tune.notes){
          const oscillator=c.createOscillator(),gain=c.createGain(),t=c.currentTime+offset;
          oscillator.frequency.value=frequency;
          gain.gain.setValueAtTime(.0001,t);
          gain.gain.linearRampToValueAtTime(this._settings.volume*.08/Math.sqrt(tune.notes.length),t+.02);
          gain.gain.exponentialRampToValueAtTime(.0001,t+duration-.01);
          oscillator.connect(gain);gain.connect(c.destination);
          oscillator.onended=()=>{oscillator.disconnect();gain.disconnect();if(preview)this.previewVoices=this.previewVoices.filter(x=>x!==oscillator)};
          if(preview)this.previewVoices.push(oscillator);oscillator.start(t);oscillator.stop(t+duration);
        }
        return true;
      } catch(_) {return false}
    }
    async previewAlarm(){
      // Explicit user gesture; never affected by automatic alarm cooldown or enable state.
      if(!await this.unlockAlarm({preview:true}))return false;
      return this._playTone(true);
    }
    notifyAlarm(){
      const now=this.now();
      if(!this._settings.alarmEnabled||now-this.lastAlarm<10000)return false;
      if(!this._playTone())return false;
      this.lastAlarm=now;return true;
    }
    dispose() {
      const c = this.context; this.context = null;
      if (c && c.state !== "closed") { try { Promise.resolve(c.close()).catch(() => {}); } catch (_) {} }
    }
  }
  return {Tour, Audio, tones:TONES.map(({id,label})=>({id,label}))};
});


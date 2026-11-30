import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

const API = "http://localhost:8000";
const SESSION_KEY = "spectre_session_id";
const VOICE_SETTINGS_KEY = "spectre_voice_settings";

const DEFAULT_VOICE_SETTINGS = {
  voiceURI: "",
  rate: 0.96,
  pitch: 1.08,
  volume: 1,
};

const FEMALE_VOICE_HINTS = [
  "female", "zira", "jenny", "aria", "samantha", "sara",
  "susan", "karen", "victoria", "hazel", "linda", "google uk english female",
  "microsoft heera", "priya", "neerja", "veena"
];

function App() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [language, setLanguage] = useState("mixed");
  const [voiceLanguage, setVoiceLanguage] = useState("en-IN");
  const [sessionId, setSessionId] = useState(null);
  const [task, setTask] = useState(null);
  const [step, setStep] = useState(0);
  const [status, setStatus] = useState("connecting");
  const [listening, setListening] = useState(false);
  const [voiceSupported, setVoiceSupported] = useState(true);
  const [voiceError, setVoiceError] = useState("");
  const [voices, setVoices] = useState([]);
  const [voiceSettings, setVoiceSettings] = useState(() => {
    try {
      return {
        ...DEFAULT_VOICE_SETTINGS,
        ...JSON.parse(localStorage.getItem(VOICE_SETTINGS_KEY) || "{}"),
      };
    } catch {
      return DEFAULT_VOICE_SETTINGS;
    }
  });
  const [voiceSettingsOpen, setVoiceSettingsOpen] = useState(false);
  const [voicePreviewing, setVoicePreviewing] = useState(false);

  const recognitionRef = useRef(null);
  const bottomRef = useRef(null);
  const sendingRef = useRef(false);

  useEffect(() => {
    let cancelled = false;

    async function initializeSession() {
      try {
        const savedSessionId = localStorage.getItem(SESSION_KEY);

        if (savedSessionId) {
          const response = await fetch(
            `${API}/sessions/${encodeURIComponent(savedSessionId)}`
          );

          if (response.ok) {
            const session = await response.json();
            if (cancelled) return;

            setSessionId(session.session_id);
            setLanguage(session.language);
            setTask(session.active_task);
            setStep(session.step_index);
            setMessages(
              session.messages.map(message => ({
                from: message.role === "user" ? "user" : "spectre",
                text: message.content,
              }))
            );
            setStatus("ready");
            return;
          }

          localStorage.removeItem(SESSION_KEY);
        }

        const response = await fetch(
          `${API}/sessions?language=${encodeURIComponent(language)}`,
          { method: "POST" }
        );
        if (!response.ok) throw new Error("Could not create a session.");

        const session = await response.json();
        if (cancelled) return;

        localStorage.setItem(SESSION_KEY, session.session_id);
        setSessionId(session.session_id);
        setMessages([{
          from: "spectre",
          text: "Hi! I'm Spectre. Tell me what you'd like help with. You can speak naturally in English, Hinglish or Marathi-English.",
        }]);
        setStatus("ready");
      } catch (error) {
        if (!cancelled) {
          console.error("Session initialization failed:", error);
          setStatus("error");
        }
      }
    }

    initializeSession();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const supported = Boolean(
      window.SpeechRecognition || window.webkitSpeechRecognition
    );
    setVoiceSupported(supported);

    if (!("speechSynthesis" in window)) return undefined;

    const loadVoices = () => {
      const available = window.speechSynthesis.getVoices();
      setVoices(available);

      if (available.length && !voiceSettings.voiceURI) {
        const femaleVoice = available.find(voice => {
          const name = voice.name.toLowerCase();
          return FEMALE_VOICE_HINTS.some(hint => name.includes(hint));
        });
        const preferred = femaleVoice ||
          available.find(voice => voice.lang?.toLowerCase() === "en-in") ||
          available.find(voice => voice.lang?.toLowerCase().startsWith("en"));

        if (preferred) {
          setVoiceSettings(current => ({ ...current, voiceURI: preferred.voiceURI }));
        }
      }
    };

    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;

    return () => {
      window.speechSynthesis.onvoiceschanged = null;
      window.speechSynthesis.cancel();
      recognitionRef.current?.abort?.();
    };
  }, []);

  useEffect(() => {
    localStorage.setItem(VOICE_SETTINGS_KEY, JSON.stringify(voiceSettings));
  }, [voiceSettings]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  function getSelectedVoice() {
    return voices.find(voice => voice.voiceURI === voiceSettings.voiceURI) || null;
  }

  function speak(text, preview = false) {
    if (!text || !("speechSynthesis" in window)) return;

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    const selectedVoice = getSelectedVoice();

    if (selectedVoice) {
      utterance.voice = selectedVoice;
      utterance.lang = selectedVoice.lang;
    } else {
      utterance.lang = language === "en" ? "en-IN" : "hi-IN";
    }

    utterance.rate = Number(voiceSettings.rate);
    utterance.pitch = Number(voiceSettings.pitch);
    utterance.volume = Number(voiceSettings.volume);

    utterance.onstart = () => { if (preview) setVoicePreviewing(true); };
    utterance.onend = () => { if (preview) setVoicePreviewing(false); };
    utterance.onerror = () => { if (preview) setVoicePreviewing(false); };

    window.speechSynthesis.speak(utterance);
  }

  function previewVoice() {
    speak(
      "Hello! I'm Spectre. It's lovely to meet you. How can I help today?",
      true
    );
  }

  async function send(text = input) {
    const clean = text.trim();
    if (!clean || !sessionId || sendingRef.current) return;

    sendingRef.current = true;
    setMessages(old => [...old, { from: "user", text: clean }]);
    setInput("");
    setVoiceError("");
    setStatus("thinking");

    try {
      const response = await fetch(`${API}/assistant`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean, language, session_id: sessionId }),
      });
      if (!response.ok) throw new Error(`Assistant request failed: ${response.status}`);

      const data = await response.json();
      if (data.session_id !== sessionId) throw new Error("Session mismatch.");

      setTask(data.task);
      setStep(data.step_index);
      setStatus(data.status);
      setMessages(old => [...old, { from: "spectre", text: data.reply }]);
      speak(data.reply);
    } catch (error) {
      console.error("Assistant request failed:", error);
      setMessages(old => [...old, {
        from: "spectre",
        text: "I can't reach the local Spectre service right now. Please check that the app is running.",
      }]);
      setStatus("error");
    } finally {
      sendingRef.current = false;
    }
  }

  function getVoiceErrorMessage(error) {
    const messages = {
      "not-allowed": "Microphone access was blocked. Allow microphone permission in your browser settings.",
      "service-not-allowed": "The browser's speech recognition service is unavailable.",
      "no-speech": "I didn't hear anything. Try speaking a little closer to your microphone.",
      "audio-capture": "No working microphone was found. Check your microphone connection.",
      "network": "The browser speech service encountered a network error.",
      "language-not-supported": "This browser doesn't support the selected recognition language.",
      "aborted": "",
    };
    return messages[error] ?? "Voice recognition failed. Please try again or type your request.";
  }

  function startListening() {
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      setVoiceSupported(false);
      setVoiceError("Voice recognition isn't supported in this browser. Try Chrome or Edge.");
      return;
    }
    if (listening) return;

    window.speechSynthesis?.cancel();
    setVoiceError("");

    const recognition = new SpeechRecognition();
    recognition.lang = voiceLanguage;
    recognition.interimResults = false;
    recognition.continuous = false;
    recognition.maxAlternatives = 3;

    recognition.onstart = () => {
      setListening(true);
      setVoiceError("");
    };
    recognition.onend = () => {
      setListening(false);
      if (recognitionRef.current === recognition) recognitionRef.current = null;
    };
    recognition.onerror = event => {
      setListening(false);
      const message = getVoiceErrorMessage(event.error);
      if (message) setVoiceError(message);
      if (recognitionRef.current === recognition) recognitionRef.current = null;
    };
    recognition.onnomatch = () => {
      setVoiceError("I couldn't recognise those words. Try again or choose another voice language.");
    };
    let submitted = false;
    recognition.onresult = event => {
      if (submitted) return;
      const result = event.results[event.results.length - 1];
      const spokenText = result?.[0]?.transcript?.trim() || "";
      if (spokenText) {
        submitted = true;
        setVoiceError("");
        send(spokenText);
      } else {
        setVoiceError("I couldn't recognise that. Please try again.");
      }
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch (error) {
      console.error("Could not start speech recognition:", error);
      recognitionRef.current = null;
      setListening(false);
      setVoiceError("Couldn't start the microphone. Please try again.");
    }
  }

  function stopListening() {
    recognitionRef.current?.stop();
    window.speechSynthesis?.cancel();
    setListening(false);
  }

  function updateVoiceSetting(key, value) {
    setVoiceSettings(current => ({ ...current, [key]: value }));
  }


  return (
    <main className="shell">
      <header>
        <div className="brand-mark">S</div>
        <div>
          <h1>Spectre</h1>
          <p>Your voice, your digital world</p>
        </div>
        <span className={`status ${status}`}>{status.replace("_", " ")}</span>
      </header>

      <section className="intro">
        <span className="eyebrow">VOICE-FIRST PHONE ASSISTANT</span>
        <h2>What would you like to do?</h2>
        <p>Ask naturally. I'll guide you one step at a time.</p>

        <div className="language">
          <label htmlFor="language">Conversation mode</label>
          <select id="language" value={language} onChange={e => setLanguage(e.target.value)} disabled={!sessionId}>
            <option value="mixed">Hinglish / Marathi-English</option>
            <option value="en">English</option>
          </select>
        </div>

        <div className="language">
          <label htmlFor="voice-language">Voice recognition language</label>
          <select id="voice-language" value={voiceLanguage} onChange={e => {
            setVoiceLanguage(e.target.value);
                    setVoiceError("");
          }} disabled={!sessionId || listening}>
            <option value="en-IN">English (India) — good starting point for Hinglish</option>
            <option value="hi-IN">Hindi (India) — for mostly Hindi speech</option>
          </select>
        </div>

        <div className="voice-settings">
          <button
            type="button"
            className="quiet"
            aria-expanded={voiceSettingsOpen}
            onClick={() => setVoiceSettingsOpen(open => !open)}
          >
            {voiceSettingsOpen ? "Hide voice settings" : "⚙ Voice settings"}
          </button>

          {voiceSettingsOpen && (
            <div className="voice-settings-panel">
              <div className="language">
                <label htmlFor="spectre-voice">Spectre's speaking voice</label>
                <select
                  id="spectre-voice"
                  value={voiceSettings.voiceURI}
                  onChange={e => updateVoiceSetting("voiceURI", e.target.value)}
                  disabled={!voices.length}
                >
                  {!voices.length && <option value="">Loading available voices…</option>}
                  {voices.map((voice, index) => (
                    <option key={`${voice.voiceURI}-${index}`} value={voice.voiceURI}>
                      {voice.name} ({voice.lang})
                      {FEMALE_VOICE_HINTS.some(hint => voice.name.toLowerCase().includes(hint)) ? " — likely female" : ""}
                    </option>
                  ))}
                </select>
                <small>Available voices depend on your browser and Windows voice packages. Gender labels are estimates based on voice names.</small>
              </div>

              <div className="language">
                <label htmlFor="voice-rate">Speaking speed: {Number(voiceSettings.rate).toFixed(2)}×</label>
                <input
                  id="voice-rate"
                  type="range"
                  min="0.8"
                  max="1.15"
                  step="0.05"
                  value={voiceSettings.rate}
                  onChange={e => updateVoiceSetting("rate", Number(e.target.value))}
                />
              </div>

              <div className="language">
                <label htmlFor="voice-pitch">Voice pitch: {Number(voiceSettings.pitch).toFixed(2)}</label>
                <input
                  id="voice-pitch"
                  type="range"
                  min="0.8"
                  max="1.3"
                  step="0.05"
                  value={voiceSettings.pitch}
                  onChange={e => updateVoiceSetting("pitch", Number(e.target.value))}
                />
              </div>

              <div className="language">
                <label htmlFor="voice-volume">Volume: {Math.round(Number(voiceSettings.volume) * 100)}%</label>
                <input
                  id="voice-volume"
                  type="range"
                  min="0.3"
                  max="1"
                  step="0.05"
                  value={voiceSettings.volume}
                  onChange={e => updateVoiceSetting("volume", Number(e.target.value))}
                />
              </div>

              <div className="voice-row">
                <button type="button" className="send" onClick={previewVoice} disabled={voicePreviewing || !voices.length}>
                  {voicePreviewing ? "Playing preview…" : "▶ Preview voice"}
                </button>
                <button type="button" className="quiet" onClick={() => {
                  window.speechSynthesis?.cancel();
                  setVoicePreviewing(false);
                  setVoiceSettings(DEFAULT_VOICE_SETTINGS);
                }}>
                  Reset voice
                </button>
              </div>
            </div>
          )}
        </div>
      </section>

      <section className="chat" aria-live="polite">
        {messages.map((message, index) => (
          <div className={`message ${message.from}`} key={index}>
            <span className="sender">{message.from === "user" ? "YOU" : "SPECTRE"}</span>
            <p>{message.text}</p>
          </div>
        ))}
        <div ref={bottomRef} />
      </section>

      <section className="composer">
        <div className="suggestions">
          <button onClick={() => send("Mera phone ka text bahut chhota hai, bada kaise karu?")} disabled={!sessionId}>
            Increase text size
          </button>
          <button onClick={() => send("Battery saver on karna hai")} disabled={!sessionId}>
            Turn on Battery Saver
          </button>
        </div>


        <div className="input-row">
          <input
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === "Enter" && send()}
            placeholder={sessionId ? "Type or speak your request..." : "Connecting to Spectre..."}
            disabled={!sessionId}
          />
          <button className="send" onClick={() => send()} disabled={!sessionId || !input.trim()}>
            Send
          </button>
        </div>

        <div className="voice-row">
          <button className={`mic ${listening ? "active" : ""}`} onClick={listening ? stopListening : startListening} disabled={!sessionId || !voiceSupported}>
            {listening ? "■ Stop listening" : "🎙 Talk to Spectre"}
          </button>
          <button className="quiet" onClick={stopListening}>Stop voice</button>
        </div>

        {voiceError && <p className="notice" role="alert">{voiceError}</p>}
        {!voiceSupported && (
          <p className="notice">Voice recognition isn't supported in this browser. Try Chrome or Edge. Text input is available.</p>
        )}
        <p className="disclaimer">Prototype guidance only. Spectre does not directly change Android settings.</p>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);

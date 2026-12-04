import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api';

export default function VoiceAssistant() {
  const [open, setOpen] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [provider, setProvider] = useState('ollama');
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [listening, setListening] = useState(false);

  const messagesEndRef = useRef(null);
  const recognitionRef = useRef(null);

  useEffect(() => {
    loadSettings();
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  async function loadSettings() {
    try {
      const { res, data } = await apiFetch('/assistant/settings');
      if (res.ok && data?.provider) {
        setProvider(data.provider);
      }
    } catch {
      // ignore
    }
  }

  async function handleProviderChange(nextProvider) {
    setProvider(nextProvider);
    try {
      await apiFetch('/assistant/settings', {
        method: 'POST',
        body: JSON.stringify({ provider: nextProvider }),
      });
    } catch {
      // ignore
    }
  }

  function speakAssistant(text) {
    fetch('/assistant/tts', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    })
      .then((r) => (r.ok ? r.blob() : Promise.reject()))
      .then((blob) => {
        const audio = new Audio(URL.createObjectURL(blob));
        audio.play();
      })
      .catch(() => {
        if ('speechSynthesis' in window) {
          const utterance = new SpeechSynthesisUtterance(text);
          utterance.rate = 0.9;
          window.speechSynthesis.speak(utterance);
        }
      });
  }

  async function sendMessage(overrideText) {
    const text = (overrideText ?? input).trim();
    if (!text) return;
    if (overrideText == null) setInput('');

    const thinkingId = Date.now() + Math.random();
    setMessages((prev) => [
      ...prev,
      { id: thinkingId - 1, role: 'user', text },
      { id: thinkingId, role: 'assistant', text: 'Thinking...', thinking: true },
    ]);

    try {
      const { res, data } = await apiFetch('/assistant/chat', {
        method: 'POST',
        body: JSON.stringify({ message: text, provider }),
      });
      const reply =
        res.ok && data?.response
          ? data.response
          : "Can't reach assistant. Is Ollama running?";

      setMessages((prev) =>
        prev.map((m) => (m.id === thinkingId ? { ...m, text: reply, thinking: false } : m))
      );

      if (autoSpeak && res.ok && data?.response) {
        speakAssistant(data.response);
      }
    } catch {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === thinkingId
            ? { ...m, text: "Can't reach assistant. Is Ollama running?", thinking: false }
            : m
        )
      );
    }
  }

  function startVoiceInput() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      alert('Speech recognition not supported. Use Chrome or Edge.');
      return;
    }

    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      return;
    }

    const recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.lang = 'en-US';

    recognition.onstart = () => setListening(true);
    recognition.onresult = (event) => {
      const text = event.results[0][0].transcript;
      setInput(text);
      sendMessage(text);
    };
    recognition.onend = () => setListening(false);
    recognition.onerror = () => setListening(false);

    recognitionRef.current = recognition;
    recognition.start();
  }

  return (
    <>
      <button
        className="assistant-fab"
        onClick={() => {
          setOpen((v) => !v);
          if (!open) loadSettings();
        }}
        title="NeuroSense Assistant"
      >
        🎤
      </button>

      {open && (
        <div className="assistant-panel">
          <div className="assistant-header">
            <span className="assistant-header-title">NeuroSense Assistant</span>
            <div className="assistant-header-btns">
              <button onClick={() => setShowSettings((s) => !s)} title="Settings">
                ⚙
              </button>
              <button onClick={() => setOpen(false)} title="Close">
                ✕
              </button>
            </div>
          </div>

          {showSettings && (
            <div className="assistant-settings">
              <label>Provider</label>
              <select
                value={provider}
                onChange={(e) => handleProviderChange(e.target.value)}
              >
                <option value="ollama">Ollama (Local)</option>
                <option value="groq">Groq (Cloud)</option>
              </select>
              <div className="checkbox-row">
                <input
                  type="checkbox"
                  id="auto-speak"
                  checked={autoSpeak}
                  onChange={(e) => setAutoSpeak(e.target.checked)}
                />
                <label htmlFor="auto-speak" style={{ margin: 0 }}>
                  Auto-speak responses
                </label>
              </div>
            </div>
          )}

          <div className="assistant-messages">
            {messages.map((m) => (
              <div
                key={m.id}
                className={`assistant-msg ${m.role} ${m.thinking ? 'thinking' : ''}`}
              >
                {m.text}
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>

          <div className="assistant-input-row">
            <input
              type="text"
              placeholder="Type a message..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && sendMessage()}
            />
            <button
              className={listening ? 'mic-active' : ''}
              onClick={startVoiceInput}
              title="Voice input"
            >
              🎤
            </button>
            <button onClick={() => sendMessage()} title="Send">
              ➤
            </button>
          </div>
        </div>
      )}
    </>
  );
}

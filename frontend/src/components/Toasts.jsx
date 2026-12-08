import React, { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { subscribeToasts } from '../lib/toastBus';
import { Icon } from './Icons';

const TONE_CLASS = { info: 'toast-info', success: 'toast-success', warn: 'toast-warn', danger: 'toast-danger' };

export default function Toasts() {
  const [items, setItems] = useState([]);

  useEffect(() => subscribeToasts((item) => {
    setItems((current) => [...current.slice(-2), item]);
    window.setTimeout(() => {
      setItems((current) => current.filter((entry) => entry.id !== item.id));
    }, 4500);
  }), []);

  return (
    <div className="toast-stack" aria-live="polite" aria-atomic="false">
      <AnimatePresence>
        {items.map((item) => (
          <motion.div
            key={item.id}
            layout
            initial={{ opacity: 0, y: -14, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, x: 48, transition: { duration: 0.22 } }}
            transition={{ type: 'spring', stiffness: 420, damping: 32 }}
            className={`toast ${TONE_CLASS[item.tone] || 'toast-info'}`}
            role="status"
          >
            <span className="toast-icon" aria-hidden="true"><Icon name={item.tone === 'success' ? 'check' : item.tone === 'warn' ? 'triangle' : item.tone === 'danger' ? 'broken-shield' : 'shield'} size={13}/></span>
            <span className="toast-body">
              <strong>{item.title}</strong>
              {item.body && <span>{item.body}</span>}
            </span>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

import axios, { isAxiosError } from 'axios';
import * as SecureStore from 'expo-secure-store';
import { create } from 'zustand';
import { useSessionStore } from './session';

const KEY = 'aquatrack.backend';
export const DEFAULT = 'http://aquatrack.local:8000';

export function normalizeAddress(input: string) {
  const match = /^(?:http:\/\/)?([a-z0-9.-]+)(?::([0-9]{1,5}))?(?:\/api)?\/?$/.exec(input.trim().toLowerCase());
  if (!match) throw new Error('Enter a local address, optionally followed by a port.');
  const [, host, port = '8000'] = match;
  const parts = host.split('.');
  const [a, b] = parts.map(Number);
  const privateIP = parts.length === 4 && parts.every(p => /^(0|[1-9]\d{0,2})$/.test(p) && +p <= 255)
    && (a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168));
  const localName = host.length <= 253 && host.endsWith('.local')
    && parts.every(p => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(p));
  if ((!privateIP && !localName) || +port < 1 || +port > 65535)
    throw new Error('Use a .local hostname or private IPv4 address with a valid port.');
  return 'http://' + host + ':' + Number(port);
}

type Connection = {
  address: string;
  status: 'connecting' | 'connected' | 'disconnected';
  editing: boolean;
  message: string;
  generation: number;
};

export const useConnection = create<Connection>(() => ({
  address: DEFAULT, status: 'connecting', editing: false, message: '', generation: 0,
}));

export function editConnection() {
  useConnection.setState({ editing: true, message: '' });
}

let pending: Promise<void> | undefined;
let initialized = false;
let failedProbes = 0;
export async function connect(input?: string, background = false): Promise<void> {
  if (pending) {
    if (background) return;
    await pending;
    return connect(input, false);
  }
  pending = validate(input, background);
  try { await pending; } finally { pending = undefined; }
}

async function validate(input: string | undefined, background: boolean) {
  const { setState, getState } = useConnection;
  try {
    if (!background) setState({ status: 'connecting', message: '' });
    if (!initialized) {
      const saved = await SecureStore.getItemAsync(KEY);
      let address = DEFAULT;
      try { if (saved) address = normalizeAddress(saved); } catch { /* Ignore invalid settings. */ }
      // Older installs have no origin associated with their tokens.
      if (saved !== address) await useSessionStore.getState().clearSession();
      setState({ address });
      initialized = true;
    }
    const current = getState();
    const address = normalizeAddress(input ?? current.address);
    const { data } = await axios.get(address + '/api/health/', { timeout: 4500, maxRedirects: 0 });
    if (data?.service !== 'aquatrack' || data?.status !== 'ok')
      throw new Error('This address did not return an AquaTrack health check.');
    if (address !== current.address) {
      setState({ generation: current.generation + 1 });
      await useSessionStore.getState().clearSession();
    }
    if (!background || current.status !== 'connected') await SecureStore.setItemAsync(KEY, address);
    failedProbes = 0;
    setState({ address, status: 'connected', message: '', editing: background && getState().editing });
  } catch (error) {
    const transient = isAxiosError(error) && (!error.response || error.response.status >= 500);
    if (background && getState().status === 'connected' && transient && ++failedProbes < 2) {
      setState({ message: 'Hub slow or unreachable. Checking again…' });
      return;
    }
    failedProbes = 0;
    setState({ status: 'disconnected', message: isAxiosError(error)
      ? 'Cannot reach AquaTrack. Check that your phone and hub share the same Wi-Fi.'
      : error instanceof Error ? error.message : 'Could not open connection settings.' });
  }
}

export function checkConnection() {
  if (!useConnection.getState().editing) void connect(undefined, true);
}

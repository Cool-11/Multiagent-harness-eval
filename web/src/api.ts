import { useEffect, useState } from 'react';
import type { components } from '../../api/client';

export type Plan = components['schemas']['Plan'];
export type Experiment = components['schemas']['Experiment'];
export type Slot = Experiment['slots'][number];
export type Timeline = components['schemas']['Timeline'];
export const endpoint = '/api/v1/experiments';
export const active = (data: Experiment) => ['queued', 'running'].includes(data.status);
export const fmt = (n: number) => n.toLocaleString('en-US');
export const numberLabel = (n: number) => String(n).padStart(3, '0');

// Callers key the view by experiment or slot. Manual refresh keeps the last good snapshot.
export function useQuery<T>(url: string, poll?: (value: T) => boolean) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number | undefined;
    async function read() {
      try {
        const response = await fetch(url, { signal });
        if (signal.aborted) return;
        if (response.status === 404) {
          setData(undefined);
          setError('未找到记录，请核对实验编号和场次。');
          return;
        }
        if (!response.ok) throw Error();
        const value: T = await response.json();
        if (signal.aborted) return;
        setData(value);
        setError('');
        if (poll?.(value)) timer = window.setTimeout(read, 1000);
      } catch {
        if (!signal.aborted) setError('无法连接服务或读取结果，请重试。');
      }
    }
    void read();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [url, poll, version]);
  return { data, error, refresh: () => setVersion(v => v + 1) };
}

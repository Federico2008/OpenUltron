// Timers in a worker keep their pace when the window is hidden, unlike the page's own.
let id: number | undefined;
self.onmessage = (e: MessageEvent<number>) => {
  clearInterval(id);
  id = self.setInterval(() => self.postMessage(0), e.data);
};

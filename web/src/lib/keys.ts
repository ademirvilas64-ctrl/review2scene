/** 键盘快捷键：正在输入框里打字或按着修饰键时不响应。 */
export function isTyping(e: KeyboardEvent): boolean {
  if (e.metaKey || e.ctrlKey || e.altKey) return true;
  const target = e.target as HTMLElement | null;
  return !!target?.closest?.("input, textarea, select, [contenteditable='true']");
}

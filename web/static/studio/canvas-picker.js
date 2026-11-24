import { el } from './dom.js';
import { icon, nodeIcon } from './icons.js';

export class NodePicker {
  constructor({ container, catalog, position, anchor, onAdd, onClose }) {
    this.container = container;
    this.catalog = catalog;
    this.position = position;
    this.anchor = anchor;
    this.onAdd = onAdd;
    this.onClose = onClose;
    this.choices = [];
    this.active = 0;
    this.input = el('input', {
      placeholder: '搜索节点名称…',
      'aria-label': '搜索并添加节点',
      role: 'combobox',
      'aria-controls': 'canvas-node-options',
      'aria-expanded': 'true',
      'aria-autocomplete': 'list',
      autocomplete: 'off'
    });
    this.list = el('div', {
      class: 'node-picker-list',
      id: 'canvas-node-options',
      role: 'listbox'
    });
    this.popup = el(
      'div',
      {
        class: 'node-picker',
        role: 'dialog',
        'aria-label': '在此添加节点'
      },
      el(
        'div',
        { class: 'node-picker-heading' },
        icon('search'),
        this.input,
        el('kbd', { text: 'Esc' })
      ),
      this.list,
      el('div', { class: 'node-picker-footer', text: '↑ ↓ 选择 · Enter 添加 · Esc 关闭' })
    );
    this.popup.addEventListener('pointerdown', (event) => event.stopPropagation());
    this.input.addEventListener('input', () => this.filter());
    this.input.addEventListener('keydown', (event) => this.keyDown(event));
    this.dismiss = (event) => {
      if (!this.popup.contains(event.target)) this.onClose();
    };
    document.addEventListener('pointerdown', this.dismiss);
    container.append(this.popup);
    this.filter();
    this.input.focus();
  }
  dispose() {
    this.popup.remove();
    document.removeEventListener('pointerdown', this.dismiss);
  }
  filter() {
    const query = this.input.value.trim().toLowerCase();
    this.choices = [...this.catalog.values()].filter((schema) =>
      `${schema.title} ${schema.type} ${schema.category} ${schema.description}`
        .toLowerCase()
        .includes(query)
    );
    this.active = 0;
    this.list.replaceChildren();
    for (const [index, schema] of this.choices.entries()) {
      const choice = el(
        'button',
        {
          class: 'node-picker-choice',
          type: 'button',
          role: 'option',
          id: `canvas-choice-${index}`,
          tabIndex: -1,
          title: schema.description,
          on: { click: () => this.add(index) }
        },
        icon(nodeIcon(schema)),
        el('span', {}, el('strong', { text: schema.title }), el('small', { text: schema.category }))
      );
      this.list.append(choice);
    }
    if (!this.choices.length) {
      this.list.append(
        el('div', {
          class: 'node-picker-empty',
          text: '没有匹配的节点，试试其他名称。'
        })
      );
    }
    this.highlight();
    this.reposition();
  }
  reposition() {
    const rect = this.container.getBoundingClientRect();
    this.popup.style.width = `${Math.min(320, rect.width - 24)}px`;
    this.popup.style.maxHeight = `${rect.height - 24}px`;
    this.popup.style.left = `${Math.max(12, Math.min(this.anchor.x, rect.width - this.popup.offsetWidth - 12))}px`;
    this.popup.style.top = `${Math.max(12, Math.min(this.anchor.y, rect.height - this.popup.offsetHeight - 12))}px`;
  }
  highlight() {
    const options = this.list.querySelectorAll('.node-picker-choice');
    options.forEach((option, index) =>
      option.setAttribute('aria-selected', String(index === this.active))
    );
    if (this.choices.length) {
      this.input.setAttribute('aria-activedescendant', options[this.active].id);
      const top = options[this.active].offsetTop - this.list.offsetTop;
      const bottom = top + options[this.active].offsetHeight;
      if (top < this.list.scrollTop) this.list.scrollTop = top;
      else if (bottom > this.list.scrollTop + this.list.clientHeight) {
        this.list.scrollTop = bottom - this.list.clientHeight;
      }
    } else this.input.removeAttribute('aria-activedescendant');
  }
  keyDown(event) {
    if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === 'Escape') this.onClose(true);
    else if (event.key === 'Enter') this.add(this.active);
    else if (this.choices.length) {
      const step = event.key === 'ArrowDown' ? 1 : -1;
      this.active = (this.active + step + this.choices.length) % this.choices.length;
      this.highlight();
    }
  }
  add(index) {
    if (this.choices[index]) this.onAdd(this.choices[index].type, this.position);
  }
}

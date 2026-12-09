import type { SystemDeclaration } from '@/lib/solo'

const base = {
  default: null, min: null, max: null, max_len: null, in_play: true,
  choices: [], subfields: [], group: 'Core', vocabulary: '',
}

/** Shaped like `GET /api/table/system` for a 13th Age campaign. */
export const AGE: SystemDeclaration = {
  key: 'age-test', name: 'Age Test',
  conditions: ['Dazed', 'Weakened'],
  fields: [
    { ...base, name: 'hp', label: 'Hit points', kind: 'whole', min: 0, max: 200, default: 20 },
    { ...base, name: 'recov', label: 'Recoveries', kind: 'whole', min: 0, max: 12, default: 8, group: 'Recovery' },
    { ...base, name: 'one_thing', label: 'One Unique Thing', kind: 'text', max_len: 120, default: '', group: 'Story' },
    { ...base, name: 'tags', label: 'Tags', kind: 'words', default: [], group: 'Story' },
    { ...base, name: 'status', label: 'Status', kind: 'words', default: [], group: 'Story', vocabulary: 'conditions' },
    { ...base, name: 'stance', label: 'Stance', kind: 'choice', choices: ['bold', 'wary'], default: 'bold', group: 'Story' },
    {
      ...base, name: 'pasts', label: 'Backgrounds', kind: 'records', default: [], group: 'Story', max_len: 8,
      subfields: [
        { ...base, name: 'what', label: 'Background', kind: 'text', default: '' },
        { ...base, name: 'bonus', label: 'Bonus', kind: 'whole', min: 0, max: 5, default: 0 },
      ],
    },
    {
      ...base, name: 'moves', label: 'Powers', kind: 'records', default: [], group: 'Powers', max_len: 30,
      subfields: [
        { ...base, name: 'title', label: 'Power', kind: 'text', default: '' },
        { ...base, name: 'spent', label: 'Used this battle', kind: 'whole', min: 0, max: 1, default: 0 },
      ],
    },
    { ...base, name: 'notes_off', label: 'Hidden', kind: 'text', in_play: false, default: '' },
  ],
}

/** Shaped like `/system` for a 5e campaign: different names, same kinds. */
export const FIVE: SystemDeclaration = {
  key: 'five-test', name: 'Five Test',
  conditions: ['Prone'],
  fields: [
    { ...base, name: 'health', label: 'Health', kind: 'whole', min: 0, max: 300, default: 10 },
    { ...base, name: 'inspiration', label: 'Inspiration', kind: 'whole', min: 0, max: 1, default: 0 },
  ],
}

export const AGE_VALUES = {
  hp: 14, recov: 6, one_thing: 'Raised by owls', tags: ['sly'], stance: 'wary',
  pasts: [{ what: 'Sailor', bonus: 2 }],
  moves: [{ title: 'Flame lash', spent: 0 }],
  notes_off: '',
}

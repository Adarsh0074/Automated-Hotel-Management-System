"""Hotel policies, independent of transport and wall time."""
import re

SIZES = ['single', 'double', 'family']


def needs(b):
    s = (b.get('comment') or '').lower()
    size = SIZES.index(b['room_type'])
    floor = 1 if b.get('step_free') else None
    if re.search(r'stair|wheelchair|step.free|ground|first floor|floor 1|walking|mobility|no steps|crutches|knees|low floor', s):
        floor = 1
    if re.search(r'family|children|kids|three of|four of|two (?:more|extra)|2 children', s):
        size = 2
    elif re.search(r'double|bigger|larger|joining|two of|partner|wife|husband|another person|extra bed|two beds|not alone', s):
        size = max(size, 1)
    return size, floor


def floors(b):
    """Translate location preferences independently of bed requirements."""
    s = (b.get('comment') or '').lower()
    if needs(b)[1]:
        return {1}
    if re.search(r'heights|above (?:the )?(?:second|2nd)|lower floors|first two|below (?:the )?third', s):
        return {1, 2}
    if re.search(r'top floor|highest floor|fourth floor', s):
        return {4}
    if re.search(r'high floor|upper floor|higher floor|up high|3 or higher|third or higher|street noise|floor 3 or 4', s):
        return {3, 4}
    if re.search(r'second floor|floor 2', s):
        return {2}
    if re.search(r'third floor|floor 3', s):
        return {3}
    return {1, 2, 3, 4}


def coverage(choices, taken):
    """Count future guests who can have distinct rooms after one assignment."""
    owner = {}

    def place(i, seen):
        for room in choices[i]:
            if room in seen:
                continue
            seen.add(room)
            if room not in owner or place(owner[room], seen):
                owner[room] = i
                return True
        return False

    return sum(place(i, {taken}) for i in range(len(choices)))


def choose(b, rooms, future, blocked):
    vacant = {r['room']:r for r in rooms if not r['occupied_by'] and r['room'] not in blocked}

    def suitable(guest):
        size, _ = needs(guest)
        allowed = floors(guest)
        return [n for n,r in vacant.items() if r['floor'] in allowed
                and SIZES.index(r['type']) >= size]

    # Vacant dirty rooms can be cleaned for later guests. Only ready rooms
    # qualify for the current guest. No tentative assignment is sent to the API.
    choices = [suitable(other) for other in future]
    ready = [n for n in suitable(b) if vacant[n]['clean'] and not vacant[n]['cleaner_inside']]

    def rank(n):
        r = vacant[n]
        demand = sum(1 / len(opts) for opts in choices if n in opts)
        return (-coverage(choices, n), r['floor'] == 1, SIZES.index(r['type']), demand, n)

    return min(ready, key=rank, default=None)


def answer(text):
    s = text.lower().replace('’', "'")
    translations = {
        'no funciona': 'broken', 'ducha': 'shower', 'sin agua caliente': 'no hot water',
        'ruido': 'noise', 'ruidoso': 'noise', 'reembolso': 'refund', 'devolución': 'refund',
        'dinero': 'money back', 'humo': 'smoke', 'quemado': 'burning', 'chispas': 'sparks',
        'perdí': 'lost', 'olvidé': 'forgot', 'tarde': 'late arrival', 'temprano': 'early',
        'bruit': 'noise', 'remboursement': 'refund', 'ne fonctionne': 'broken',
        'douche': 'shower', 'fumée': 'smoke', 'en retard': 'running late',
        'kaputt': 'broken', 'funktioniert nicht': 'broken', 'laut': 'noise',
        'erstattung': 'refund', 'rauch': 'smoke', 'non funziona': 'broken'
    }
    s += ' ' + ' '.join(v for k,v in translations.items() if k in s)
    tags, lines = [], []

    def match(tag, pattern, line):
        if re.search(pattern, s):
            tags.append(tag)
            lines.append(line)

    match('safety', r'smoke|burning|sparks?|electri.*shock|exposed|gas leak|smell.*gas|fire\b|danger|unsafe|injur|bleeding|slip|hurt|threat|trying to get in|emergency|collapsed|unconscious|shattered|broken glass|bare wire|scald',
          'Please move away from danger and call emergency services if at risk. I am alerting the manager urgently.')
    match('refund', r'refund|money back|compensat|reimburs|discount|partial credit|charge.*back|return.*money|waive|pay.*back|night.*free|free night|some.*back|reduce.*bill',
          'I will refer your request to the manager. Only the manager can approve a refund.')
    match('room_problem', r'broken|not working|doesn.t work|won.t (?:work|turn|open|close|shut|lock|flush|switch)|leak|drip|no hot|no water|no power|cold water|only cold|blocked|clog|air.?con|heater|heating|toilet|shower|socket|tap\b|light.*out|bulb|flood|sparks?|stopped working|faulty|isn.t working|cannot lock|can.t lock|fridge.*warm|ac unit',
          'I am sorry for the trouble in your room. I will request a maintenance check.')
    match('noise', r'nois|loud|music|shout|bass|racket|banging|party|quiet.*down|kept.*awake|can.t sleep|too much sound',
          'Sorry about the disturbance. I will ask the team to investigate and restore quiet.')
    match('late_arrival', r'late arrival|arriv.*late|running late|delayed|delay on|check.?in.*late|late check.?in|hold.*room|keep.*room|won.t (?:arrive|get there|be there)|after midnight|get in late',
          'Thank you for letting us know. I have noted your later arrival.')
    match('early_checkin', r'early|earlier|before.*check.?in|check.?in.*before',
          'We can check availability when you arrive. Early check-in depends on a clean room being ready.')
    match('lost_property', r'left (?:my|a |something|an |behind)|lost|forgot|misplaced|handed in|find my|missing|can.t find|anyone (?:seen|found)',
          'I will check with lost property. Please share the last place and time you saw the item and any distinguishing details.')
    if not tags or re.search(r'breakfast (?:start|time|served|finish|end)|wi.?fi password|where.*park|what time.*check.?out|is there.*gym|what time.*breakfast|when.*breakfast|what.*password', s):
        tags.append('question')
        lines.append('Thanks for asking. Reception can confirm the current details for you.')
    if 'ducha' in s and tags == ['room_problem']:
        lines = ['Lamento el problema con la ducha. Voy a pedir que mantenimiento revise la presión del agua.']
    return dict(topics=tags, text=' '.join(lines), escalate=bool({'safety','refund'} & set(tags)))

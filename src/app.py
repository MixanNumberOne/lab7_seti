from flask import Flask, render_template, request, jsonify, Response, redirect, url_for
import json
import os
import uuid
from datetime import datetime
import queue

app = Flask(__name__, template_folder='../html')

# Paths
QUESTIONS_FILE = os.path.join(os.path.dirname(__file__), 'questions.json')
RESULTS_FILE = os.path.join(os.path.dirname(__file__), 'results.json')

# Global variable for SSE subscribers
subscribers = []

def load_questions():
    """Load questions from JSON file."""
    with open(QUESTIONS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def load_results():
    """Load results from JSON file, create if doesn't exist."""
    if not os.path.exists(RESULTS_FILE):
        default = {"attempts": [], "statistics": {"total_attempts": 0, "average_score": 0}}
        with open(RESULTS_FILE, 'w', encoding='utf-8') as f:
            json.dump(default, f, indent=2)
        return default
    with open(RESULTS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_results(data):
    """Save results to JSON file."""
    with open(RESULTS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)

def broadcast_event(event_data):
    """Send event to all SSE subscribers."""
    for q in subscribers[:]:
        try:
            q.put(json.dumps(event_data))
        except Exception:
            subscribers.remove(q)

def validate_answer(question, user_answer):
    """Check if user's answer is correct."""
    correct = question['correct_answer']
    if question['type'] == 'open':
        # For open questions, compare case-insensitive and strip whitespace
        return user_answer.strip().lower() == correct.lower()
    else:
        return user_answer == correct

def calculate_score(answers, questions):
    """Calculate score based on answers."""
    score = 0
    total = len(questions)
    details = []
    for q in questions:
        user_answer = answers.get(str(q['id']), '').strip()
        is_correct = validate_answer(q, user_answer)
        if is_correct:
            score += q['points']
        details.append({
            'question_id': q['id'],
            'question_text': q['text'],
            'user_answer': user_answer,
            'correct_answer': q['correct_answer'],
            'is_correct': is_correct
        })
    percent = int((score / total) * 100) if total > 0 else 0
    return score, total, percent, details

@app.route('/')
def home():
    """Single page with quiz and results table."""
    questions = load_questions()
    results_data = load_results()
    return render_template('single.html', 
                           questions=questions,
                           attempts=results_data['attempts'],
                           stats=results_data['statistics'])

@app.route('/quiz')
def quiz():
    """Legacy quiz page - redirect to single page."""
    return redirect(url_for('home'))

@app.route('/results')
def results():
    """Legacy results page - redirect to single page."""
    return redirect(url_for('home'))

@app.route('/submit', methods=['POST'])
def submit():
    """Process quiz submission."""
    data = request.form
    questions = load_questions()
    
    # Calculate score
    score, total, percent, details = calculate_score(data, questions)
    
    # Create attempt record
    attempt = {
        'attempt_id': str(uuid.uuid4()),
        'timestamp': datetime.now().isoformat(),
        'user_ip': request.remote_addr,
        'score': score,
        'total': total,
        'percent': percent,
        'details': details
    }
    
    # Save to results
    results = load_results()
    results['attempts'].append(attempt)
    results['statistics']['total_attempts'] = len(results['attempts'])
    if results['attempts']:
        avg = sum(a['percent'] for a in results['attempts']) / len(results['attempts'])
        results['statistics']['average_score'] = round(avg, 1)
    save_results(results)
    
    # Broadcast new attempt to subscribers
    broadcast_event({
        'type': 'new_attempt',
        'attempt': attempt
    })
    
    # Redirect back to home page with anchor to results
    return redirect(url_for('home') + '#results')

@app.route('/api/attempts')
def api_attempts():
    """JSON API for all attempts."""
    results_data = load_results()
    return jsonify(results_data)

@app.route('/api/attempt/<attempt_id>')
def api_attempt(attempt_id):
    """JSON API for a specific attempt's details."""
    results_data = load_results()
    for attempt in results_data['attempts']:
        if attempt['attempt_id'] == attempt_id:
            return jsonify(attempt)
    return jsonify({'error': 'Attempt not found'}), 404

@app.route('/stream')
def stream():
    """Server-Sent Events stream for real-time updates."""
    def event_stream():
        q = queue.Queue()
        subscribers.append(q)
        try:
            # Send a welcome message
            yield f"data: {json.dumps({'type': 'connected'})}\n\n"
            while True:
                msg = q.get()
                yield f"data: {msg}\n\n"
        except GeneratorExit:
            # Remove client when disconnected
            if q in subscribers:
                subscribers.remove(q)
    
    return Response(event_stream(), content_type='text/event-stream')

@app.route('/clear', methods=['POST'])
def clear_results():
    """Clear all results (admin endpoint)."""
    default = {"attempts": [], "statistics": {"total_attempts": 0, "average_score": 0}}
    save_results(default)
    subscribers.clear()
    return jsonify({"message": "Results cleared"})

if __name__ == '__main__':
    # Ensure results file exists
    load_results()
    app.run(debug=True, host='0.0.0.0', port=5000)
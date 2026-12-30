// Simple client-side search UI. Expects `tags.json` in same directory.

let all = [];
let sourceFolder = '';
let feedbackByPath = {};
let customTags = [];

function normalize(s){return s.trim().toLowerCase();}

async function loadData(){
  try {
    const resp = await fetch('tags.json');
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();

    // Handle both old and new format
    if (data.images) {
      all = data.images;
      sourceFolder = data.sourceFolder || '';
    } else if (Array.isArray(data)) {
      all = data;
      sourceFolder = '';
    }
    const feedbackResponse = await fetch('/api/feedback');
    if (feedbackResponse.ok) {
      const feedback = await feedbackResponse.json();
      feedbackByPath = feedback.votes || {};
    }
  } catch (e) {
    console.error('Failed to load tags.json:', e);
    document.getElementById('results').innerHTML = `
      <div style="color:red;padding:20px;">
        <strong>Error loading tags.json</strong><br/>
        ${e.message}<br/><br/>
        <strong>Fix:</strong> Serve the web/ folder via HTTP (don't open file:// directly)<br/>
        Run: <code>python -m http.server 8000</code><br/>
        Then open: <code>http://localhost:8000/web/index.html</code>
      </div>
    `;
    return;
  }
  renderTagList();
  await loadCustomTags();
}

async function loadCustomTags() {
  const status = document.getElementById('custom-tag-status');
  try {
    const response = await fetch('/api/custom-tags');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    customTags = Array.isArray(data.tags) ? data.tags : [];
    document.getElementById('custom-tags-list').textContent = customTags.length
      ? `Saved for future scans: ${customTags.join(', ')}`
      : '';
  } catch (error) {
    status.textContent = 'Could not load saved model tags.';
  }
}

async function submitCustomTag(event) {
  event.preventDefault();
  const input = document.getElementById('custom-tag-input');
  const status = document.getElementById('custom-tag-status');
  const tag = normalize(input.value).replace(/\s+/g, ' ');
  if (!tag) return;

  try {
    const response = await fetch('/api/custom-tags', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tag })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    customTags = Array.isArray(data.tags) ? data.tags : [];
    input.value = '';
    status.textContent = 'Saved. This tag will be used in the next scan.';
    document.getElementById('custom-tags-list').textContent = `Saved for future scans: ${customTags.join(', ')}`;
  } catch (error) {
    status.textContent = `Could not save tag: ${error.message}`;
  }
}

function renderTagList(){
  const container = document.getElementById('tags');
  const set = new Set();
  all.forEach(item => item.tags.forEach(t => set.add(normalize(t))));
  const tags = Array.from(set).sort();
  container.innerHTML = '';
  tags.forEach(t =>{
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = t;
    btn.style.margin='4px';
    btn.onclick = ()=>{
      const q = document.getElementById('q');
      const selectedTags = q.value.split(',').map(tag => tag.trim()).filter(Boolean);
      if (!selectedTags.includes(t)) selectedTags.push(t);
      q.value = `${selectedTags.join(', ')}, `;
      onSearch();
    };
    container.appendChild(btn);
  });
}

function getImagePath(item) {
  // Use fullPath if available (Windows file path), otherwise use path
  if (item.fullPath) {
    return item.fullPath;
  }
  // Fallback: construct from sourceFolder + relative path
  if (sourceFolder && item.path) {
    return sourceFolder + '/' + item.path;
  }
  return item.path;
}

function renderResults(items){
  const cont = document.getElementById('results');
  cont.innerHTML='';
  if(items.length === 0){
    cont.innerHTML = '<p>No images found matching your search.</p>';
    return;
  }
  items.forEach(it =>{
    const card = document.createElement('div');
    card.className='card';
    const media = document.createElement('div');
    media.className = 'image-container';
    const img = document.createElement('img');
    
    // Use /img proxy endpoint
    const imgPath = getImagePath(it);
    img.src = '/img?path=' + encodeURIComponent(imgPath);
    img.alt = it.path;
    img.onerror = ()=> {
      img.style.opacity = '0.3';
      img.title = 'Image: ' + it.path;
      const placeholder = document.createElement('div');
      placeholder.style.cssText = 'width:100%;height:120px;background:#f0f0f0;display:flex;align-items:center;justify-content:center;font-size:12px;color:#999;';
      placeholder.textContent = '?? ' + it.path.split('/').pop();
      media.replaceChild(placeholder, img);
    };
    media.appendChild(img);

    const controls = document.createElement('div');
    controls.className = 'feedback-controls';
    const savedVote = feedbackByPath[it.fullPath]?.vote;
    [['up', 1, 'Tags are accurate'], ['down', -1, 'Tags are inaccurate']].forEach(([icon, vote, label]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'feedback-button';
      button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icon === 'up' ? 'M1 21h4V9H1v12zM23 10c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z' : 'M15 3H6c-.83 0-1.54.5-1.84 1.22L1.14 11.27c-.09.23-.14.47-.14.73v2c0 1.1.9 2 2 2h6.31l-.95 4.57-.03.32c0 .41.17.79.44 1.06L9.83 23l6.58-6.59c.36-.36.59-.86.59-1.41V5c0-1.1-.9-2-2-2zm4 0v12h4V3h-4z'}"/></svg>`;
      button.title = label;
      button.setAttribute('aria-label', label);
      button.setAttribute('aria-pressed', String(savedVote === vote));
      if (savedVote === vote) button.classList.add('selected');
      button.onclick = () => submitFeedback(it, vote, controls);
      controls.appendChild(button);
    });
    card.appendChild(media);

    const p = document.createElement('div');
    p.className = 'card-tags';
    (it.tags || []).forEach(t=>{
      const span = document.createElement('span');
      span.className='tag';
      span.textContent = t;
      p.appendChild(span);
    });
    card.appendChild(p);

    const actions = document.createElement('div');
    actions.className = 'card-actions';
    const editButton = document.createElement('button');
    editButton.type = 'button';
    editButton.textContent = 'Edit tags';
    const editor = document.createElement('input');
    editor.className = 'tag-editor';
    editor.value = (it.tags || []).join(', ');
    editor.placeholder = 'Enter corrected tags, separated by commas';
    editor.hidden = true;
    const saveButton = document.createElement('button');
    saveButton.type = 'button';
    saveButton.textContent = 'Save';
    saveButton.hidden = true;
    editButton.onclick = () => {
      editor.hidden = !editor.hidden;
      saveButton.hidden = editor.hidden;
      if (!editor.hidden) editor.focus();
    };
    saveButton.onclick = () => submitTagCorrection(it, editor.value, card);
    actions.append(editButton, controls, editor, saveButton);
    card.appendChild(actions);
    cont.appendChild(card);
  });
}

async function submitFeedback(item, vote, controls) {
  const status = controls.querySelector('.feedback-status') || document.createElement('span');
  status.className = 'feedback-status';
  status.textContent = 'Saving…';
  if (!status.parentElement) controls.appendChild(status);
  try {
    const response = await fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fullPath: item.fullPath, vote })
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    feedbackByPath[item.fullPath] = { vote };
    controls.querySelectorAll('.feedback-button').forEach(button => {
      const selected = button.getAttribute('aria-label') === (vote === 1 ? 'Tags are accurate' : 'Tags are inaccurate');
      button.classList.toggle('selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
    status.textContent = 'Saved';
  } catch (error) {
    status.textContent = 'Could not save';
    console.error('Failed to save tag feedback:', error);
  }
  window.setTimeout(() => status.remove(), 1800);
}

async function submitTagCorrection(item, value, card) {
  const tags = [...new Set(value.split(',').map(normalize).filter(Boolean))];
  try {
    const response = await fetch('/api/tag-corrections', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fullPath: item.fullPath, tags })
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    item.tags = tags;
    item.tagScores = {};
    renderTagList();
    onSearch();
  } catch (error) {
    let status = card.querySelector('.correction-status');
    if (!status) {
      status = document.createElement('span');
      status.className = 'correction-status';
      card.querySelector('.card-actions').appendChild(status);
    }
    status.textContent = 'Could not save tags';
    console.error('Failed to save tag corrections:', error);
  }
}

function onSearch(){
  const q = document.getElementById('q').value;
  const terms = q.split(/[ ,]+/).map(normalize).filter(x=>x);

  // If search is empty, show no results
  if(terms.length === 0){ 
    document.getElementById('results').innerHTML = '<p style="color:#999;">Enter a search term to see images</p>';
    return; 
  }

  // Filter images: show only those matching ALL search terms
  const out = all.filter(item => {
    const itemTags = item.tags.map(normalize);
    return terms.every(t => itemTags.includes(t));
  });
  renderResults(out);
}

window.addEventListener('load', ()=>{
  loadData();
  document.getElementById('custom-tag-form').addEventListener('submit', submitCustomTag);
  document.getElementById('q').addEventListener('input', onSearch);
  document.getElementById('clear').addEventListener('click', ()=>{
    document.getElementById('q').value=''; 
    document.getElementById('results').innerHTML = '<p style="color:#999;">Enter a search term to see images</p>';
  });
  
  // Log to verify script loaded
  console.log('Search.js loaded - using file:// protocol');
});

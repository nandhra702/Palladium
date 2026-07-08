// === SCENE SETUP ===
const scene = new THREE.Scene();

const camera = new THREE.PerspectiveCamera(75, window.innerWidth / window.innerHeight, 0.1, 1000);
camera.position.z = 30;

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setSize(window.innerWidth, window.innerHeight);
document.getElementById('canvas-container').appendChild(renderer.domElement);

// === STARRY BACKGROUND ===
const starGeometry = new THREE.BufferGeometry();
const starCount = 5000;
const starPositions = new Float32Array(starCount * 3);

for (let i = 0; i < starCount * 3; i += 3) {
    starPositions[i] = (Math.random() - 0.5) * 100;
    starPositions[i + 1] = (Math.random() - 0.5) * 100;
    starPositions[i + 2] = (Math.random() - 0.5) * 100;
}

starGeometry.setAttribute('position', new THREE.BufferAttribute(starPositions, 3));
const stars = new THREE.Points(starGeometry, new THREE.PointsMaterial({ color: 0xffffff, size: 0.1 }));
scene.add(stars);

// === GLOBE ===
const globeTexture = new THREE.TextureLoader().load("../../backend/news/static/news/equitangular_daymap.jpg");
const globe = new THREE.Mesh(
    new THREE.SphereGeometry(1, 64, 64),
    new THREE.MeshPhongMaterial({
        map: globeTexture,
        shininess: 25,
        specular: 0x333333
    })
);
scene.add(globe);

// === LAT/LON → 3D VECTOR ===
function latLonToVector3(lat, lon, radius = 1.05) {
    const phi = (90 - lat) * Math.PI / 180;
    const theta = (lon + 180) * Math.PI / 180;
    return new THREE.Vector3(
        -(radius * Math.sin(phi) * Math.cos(theta)),
        radius * Math.cos(phi),
        radius * Math.sin(phi) * Math.sin(theta)
    );
}

// === MARKERS ===
const markerMaterial = new THREE.MeshBasicMaterial({ color: 0xff0000 });
const markerHoverMaterial = new THREE.MeshBasicMaterial({ color: 0xff6600 });
const markerGeometry = new THREE.SphereGeometry(0.08, 16, 16);

// Corresponding to the target countries in fetcher.py
const countries = [
    { name: "United States", code: "us", lat: 38.895, lon: -77.036 },
    { name: "United Kingdom", code: "gb", lat: 51.5074, lon: -0.1278 },
    { name: "India", code: "in", lat: 20.6, lon: 78.96 },
    { name: "Australia", code: "au", lat: -25.2744, lon: 133.775 },
    { name: "Canada", code: "ca", lat: 56.130, lon: -106.346 },
    { name: "Singapore", code: "sg", lat: 1.3521, lon: 103.8198 }
];

const markers = [];
countries.forEach(c => {
    const marker = new THREE.Mesh(markerGeometry, markerMaterial.clone());
    marker.position.copy(latLonToVector3(c.lat, c.lon));
    marker.userData = { country: c.name, code: c.code };
    scene.add(marker);
    markers.push(marker);
});

// === LIGHTING ===
scene.add(new THREE.AmbientLight(0xffffff, 0.9));
scene.add(new THREE.DirectionalLight(0xffffff, 1));

// === CONTROLS & RAYCASTER ===
let isDragging = false;
let previousMousePosition = { x: 0, y: 0 };
let rotation = { x: 0, y: 0 };

const raycaster = new THREE.Raycaster();
const mouse = new THREE.Vector2();

renderer.domElement.addEventListener("mousedown", (e) => {
    isDragging = true;
    previousMousePosition = { x: e.clientX, y: e.clientY };
});

renderer.domElement.addEventListener("mousemove", (e) => {
    if (!isDragging) {
        mouse.x = (e.clientX / window.innerWidth) * 2 - 1;
        mouse.y = -(e.clientY / window.innerHeight) * 2 + 1;
        raycaster.setFromCamera(mouse, camera);
        const hits = raycaster.intersectObjects(markers);
        markers.forEach(m => m.material.color.set(0xff0000));
        if (hits.length > 0) {
            hits[0].object.material.color.set(0xff6600);
            renderer.domElement.style.cursor = 'pointer';
        } else {
            renderer.domElement.style.cursor = 'grab';
        }
    } else {
        rotation.y += (e.clientX - previousMousePosition.x) * 0.004;
        rotation.x += (e.clientY - previousMousePosition.y) * 0.004;
        rotation.x = Math.max(-1.2, Math.min(1.2, rotation.x));
        previousMousePosition = { x: e.clientX, y: e.clientY };
    }
});

renderer.domElement.addEventListener("mouseup", () => isDragging = false);

let targetRotation = null;
let targetZoom = null;
let cameraOffset = { x: 0, y: 0 };
let targetOffset = { x: 0, y: 0 };

window.addEventListener("click", (event) => {
    if (isDragging) return;
    mouse.x = (event.clientX / window.innerWidth) * 2 - 1;
    mouse.y = -(event.clientY / window.innerHeight) * 2 + 1;
    raycaster.setFromCamera(mouse, camera);
    const hits = raycaster.intersectObjects(markers);

    if (hits.length > 0) {
        const marker = hits[0].object;
        focusOnMarker(marker);
        openSidePanel(marker.userData.country, marker.userData.code);
    }
});

function focusOnMarker(marker) {
    const v = marker.position.clone().normalize();
    targetRotation = { x: Math.asin(v.y), y: Math.atan2(v.x, v.z) };
    targetZoom = 2.5;
    targetOffset = { x: -1.5, y: 0 }; // Shift globe left
}

// === SUPABASE SETUP ===
const SUPABASE_URL = "https://mydfflfgggqoliryamtn.supabase.co"
// Using the anon key from the previous globe.js
const SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im15ZGZmbGZnZ2dxb2xpcnlhbXRuIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NjE2Nzg5NTksImV4cCI6MjA3NzI1NDk1OX0.mVM685NQKkxUV0ja5TZC3jf3uio9HhW6_ugVLHmgb5U"
const supabaseClient = window.supabase.createClient(SUPABASE_URL, SUPABASE_KEY);

const TABLE_NAME = "framing_analysis_news";
let currentNewsItems = [];

// === UI FUNCTIONS ===

async function openSidePanel(countryName, countryCode) {
    const panel = document.getElementById("infoPanel");
    const title = document.getElementById("countryTitle");
    const content = document.getElementById("panelContent");

    title.textContent = countryName;
    panel.style.width = "400px";
    content.innerHTML = '<div class="loader"></div><p style="text-align:center;margin-top:10px;">Loading news framing...</p>';

    try {
        const { data, error } = await supabaseClient
            .from(TABLE_NAME)
            .select('*')
            .eq('country_code', countryCode)
            .order('created_at', { ascending: false })
            .limit(15);
        
        if (error) throw error;
        displayNewsData(data);
    } catch (error) {
        console.error('Error fetching data:', error);
        content.innerHTML = '<p style="color: #ffcccc;">Error loading news.</p>';
    }
}

function displayNewsData(newsItems) {
    const content = document.getElementById("panelContent");
    if (!newsItems || newsItems.length === 0) {
        content.innerHTML = '<p style="opacity: 0.7;">No news available for this country.</p>';
        return;
    }

    currentNewsItems = newsItems;
    let html = '';
    
    newsItems.forEach((item, index) => {
        const hasAnalysis = item.analysis && item.cluster_id;
        html += `
            <div class="news-item" data-index="${index}">
                <h3 style="margin: 0 0 10px 0; font-size: 1.05rem;">${item.headline || 'Untitled'}</h3>
                <div style="margin-bottom: 8px; font-size: 0.8rem; opacity: 0.8;">Source: ${item.source_name}</div>
                ${hasAnalysis ? '<span style="background: rgba(255,183,77,0.3); color: #ffb74d; padding: 3px 8px; border-radius: 4px; font-size: 0.75rem; font-weight: bold;">🌍 Framing Analysis Available</span>' : ''}
            </div>
        `;
    });

    content.innerHTML = html;

    document.querySelectorAll('.news-item').forEach(el => {
        el.addEventListener('click', () => {
            const index = parseInt(el.getAttribute('data-index'));
            openArticleModal(currentNewsItems[index]);
        });
    });
}

function getToneColor(score) {
    if (score < -0.3) return '#ef4444'; // Red
    if (score > 0.3) return '#10b981';  // Green
    return '#9ca3af';                   // Gray
}

async function openArticleModal(newsItem) {
    const modal = document.getElementById('articleModal');
    document.getElementById('modalHeadline').textContent = newsItem.headline;
    document.getElementById('mainArticleContent').innerHTML = `<p>${newsItem.content}</p>`;
    
    const linkBtn = document.getElementById('modalLink');
    if (newsItem.url) {
        linkBtn.href = newsItem.url;
        linkBtn.style.display = 'inline-block';
    } else {
        linkBtn.style.display = 'none';
    }

    const framingContainer = document.getElementById('framingAnalysisContainer');
    
    // Check if this article has an analysis
    if (newsItem.analysis && newsItem.cluster_id) {
        framingContainer.style.display = 'block';
        
        // Ensure analysis is an object
        let analysisObj = newsItem.analysis;
        if (typeof analysisObj === 'string') {
            try { analysisObj = JSON.parse(analysisObj); } catch(e) {}
        }
        
        document.getElementById('eventSummary').textContent = "Shared Event: " + (analysisObj.event_summary || "Unknown Event");
        document.getElementById('crossCountrySummary').textContent = analysisObj.cross_country_summary || "No summary available.";
        
        const grid = document.getElementById('perspectivesGrid');
        grid.innerHTML = '<div style="text-align:center;"><div class="loader"></div></div>';
        
        // Fetch all articles in the same cluster to show cross-country comparison
        try {
            const { data, error } = await supabaseClient
                .from(TABLE_NAME)
                .select('*')
                .eq('cluster_id', newsItem.cluster_id);
                
            if (!error && data) {
                let cardsHtml = '';
                
                // Group by country to avoid duplicates if multiple articles from same country exist
                const countryMap = {};
                data.forEach(a => {
                    if (!countryMap[a.country_name]) countryMap[a.country_name] = a;
                });
                
                Object.values(countryMap).forEach(a => {
                    let a_analysis = a.analysis;
                    if (typeof a_analysis === 'string') {
                        try { a_analysis = JSON.parse(a_analysis); } catch(e) {}
                    }
                    
                    if (a_analysis) {
                        const tone = parseFloat(a_analysis.tone_score || 0);
                        const tonePercent = ((tone + 1) / 2) * 100; // Map -1..1 to 0..100%
                        const toneColor = getToneColor(tone);
                        const isCurrent = a.id === newsItem.id;
                        
                        let keywordsHtml = '';
                        if (a_analysis.loaded_language && Array.isArray(a_analysis.loaded_language)) {
                            keywordsHtml = a_analysis.loaded_language.map(k => `<span class="badge">${k}</span>`).join('');
                        }
                        
                        cardsHtml += `
                            <div class="country-card" ${isCurrent ? 'style="border-color: rgba(255,183,77,0.5);"' : ''}>
                                <h4 style="margin: 0 0 10px 0;">${a.country_name} ${isCurrent ? '(This Article)' : ''}</h4>
                                <div style="font-size: 0.85rem; opacity: 0.9;">
                                    <strong>Perspective:</strong> ${a_analysis.perspective || 'N/A'}<br><br>
                                    <strong>Emphasized:</strong> ${a_analysis.emphasized || 'N/A'}<br><br>
                                    <strong>Omitted:</strong> ${a_analysis.omitted || 'N/A'}
                                </div>
                                <div style="margin-top: 15px;">
                                    <div style="font-size: 0.8rem;">Tone Score: ${tone.toFixed(2)}</div>
                                    <div class="tone-bar-container">
                                        <div class="tone-bar-fill" style="width: ${tonePercent}%; background-color: ${toneColor};"></div>
                                    </div>
                                </div>
                                ${keywordsHtml ? `<div style="margin-top: 10px;"><strong style="font-size:0.8rem;">Keywords:</strong><br>${keywordsHtml}</div>` : ''}
                            </div>
                        `;
                    }
                });
                
                grid.innerHTML = cardsHtml;
            } else {
                grid.innerHTML = '<p>Could not load comparison data.</p>';
            }
        } catch (e) {
            grid.innerHTML = '<p>Error loading comparison.</p>';
        }
        
    } else {
        framingContainer.style.display = 'none';
    }

    modal.style.display = 'flex';
}

document.getElementById('closeModalBtn').addEventListener('click', () => {
    document.getElementById('articleModal').style.display = 'none';
});

document.getElementById("closePanel").addEventListener("click", () => {
    document.getElementById("infoPanel").style.width = "0";
    targetZoom = null;
    targetOffset = { x: 0, y: 0 };
    targetRotation = null;
});

// === ANIMATION LOOP ===
function animate() {
    requestAnimationFrame(animate);

    if (targetRotation) {
        rotation.x += (targetRotation.x - rotation.x) * 0.05;
        rotation.y += (targetRotation.y - rotation.y) * 0.05;
    }

    cameraOffset.x += (targetOffset.x - cameraOffset.x) * 0.05;
    cameraOffset.y += (targetOffset.y - cameraOffset.y) * 0.05;

    const radius = targetZoom || 3;
    camera.position.x = radius * Math.sin(rotation.y) * Math.cos(rotation.x) + cameraOffset.x;
    camera.position.y = radius * Math.sin(rotation.x) + cameraOffset.y;
    camera.position.z = radius * Math.cos(rotation.y) * Math.cos(rotation.x);
    camera.lookAt(cameraOffset.x, cameraOffset.y, 0);

    renderer.render(scene, camera);
}

animate();

window.addEventListener("resize", () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
});

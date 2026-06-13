/**
 * Aurora - WebSocket client for LED matrix control
 * Supports Paint mode (finger painting) and Pattern mode (server-generated patterns)
 */

class AuroraApp {
    constructor() {
        this.userStorageKey = 'aurora.currentUser';
        this.canvas = document.getElementById('paint-canvas');
        this.ctx = this.canvas.getContext('2d');
        this.ws = null;
        this.matrixWidth = 32;
        this.matrixHeight = 18;
        this.scale = 10;
        this.color = [255, 255, 255];
        this.radius = 1;
        this.brushShape = 'oval';
        this.brushWidth = 1;
        this.brushHeight = 1;
        this.brushRotation = 0;
        this.isDrawing = false;
        this.lastPos = null;
        this.decayRate = 0;
        this.lastFrameTime = 0;

        // Mode: "paint", "pattern", or "code"
        this.mode = "paint";

        // Available drawers
        this.drawers = [];
        this.activeDrawer = null;
        this.userOptions = this.getUserOptions();
        this.storedUser = this.loadStoredUser();
        this.currentUser = this.storedUser || this.userOptions[0] || "Greg";
        this.savedItems = [];
        this.nextRandomizeSeed = 42;
        this.lastRandomizeSeed = null;

        // Float buffer for smooth fading
        this.floatBuffer = null;

        // Stroke history for undo/redo
        this.undoStack = [];       // Array of Float32Array snapshots
        this.redoStack = [];       // Array of Float32Array snapshots
        this.maxUndoLevels = 50;
        this.currentStroke = null;  // Tracks in-progress stroke metadata
        this.strokeHistory = [];    // Completed stroke metadata (color, brush, path)

        this.init();
    }

    init() {
        this.setupCanvas();
        this.setupPreviewCanvas();
        this.setupControls();
        this.setupModeToggle();
        this.setupKeyboardShortcuts();
        this.connect();
        this.startRenderLoop();
    }

    getUserOptions() {
        return Array.from(document.getElementById('user-select').options, (option) => option.value);
    }

    loadStoredUser() {
        try {
            const user = window.localStorage.getItem(this.userStorageKey);
            return this.userOptions.includes(user) ? user : null;
        } catch {
            return null;
        }
    }

    storeUser(user) {
        try {
            window.localStorage.setItem(this.userStorageKey, user);
        } catch {
            // The app still works if private browsing blocks localStorage.
        }
    }

    initFloatBuffer(values = null) {
        const expectedLength = this.matrixWidth * this.matrixHeight * 3;
        const nextBuffer = new Float32Array(expectedLength);

        if (Array.isArray(values) && values.length === expectedLength) {
            nextBuffer.set(values);
        } else if (this.floatBuffer && this.floatBuffer.length === expectedLength) {
            nextBuffer.set(this.floatBuffer);
        }

        this.floatBuffer = nextBuffer;
    }

    setupCanvas() {
        this.updateCanvasSize();
        this.ctx.fillStyle = '#000';
        this.ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);

        // Mouse events
        this.canvas.addEventListener('mousedown', (e) => this.handlePointerStart(e));
        this.canvas.addEventListener('mousemove', (e) => this.handlePointerMove(e));
        this.canvas.addEventListener('mouseup', () => this.handlePointerEnd());
        this.canvas.addEventListener('mouseleave', () => this.handlePointerEnd());

        // Touch events
        this.canvas.addEventListener('touchstart', (e) => {
            e.preventDefault();
            this.handlePointerStart(e.touches[0]);
        });
        this.canvas.addEventListener('touchmove', (e) => {
            e.preventDefault();
            this.handlePointerMove(e.touches[0]);
        });
        this.canvas.addEventListener('touchend', (e) => {
            e.preventDefault();
            this.handlePointerEnd();
        });

        window.addEventListener('resize', () => {
            this.updateCanvasSize();
            this.updatePreviewCanvasSize();
        });
    }

    updateCanvasSize() {
        const container = document.getElementById('canvas-container');
        const maxWidth = container.clientWidth * 0.98;
        const maxHeight = container.clientHeight * 0.98;

        // Skip if container is hidden (0 dimensions)
        if (maxWidth <= 0 || maxHeight <= 0) return;

        const scaleX = maxWidth / this.matrixWidth;
        const scaleY = maxHeight / this.matrixHeight;
        this.scale = Math.max(1, Math.floor(Math.min(scaleX, scaleY)));

        this.canvas.width = this.matrixWidth * this.scale;
        this.canvas.height = this.matrixHeight * this.scale;

        if (!this.floatBuffer) {
            this.initFloatBuffer();
        }

        this.renderBufferToCanvas();
    }

    setupModeToggle() {
        document.getElementById('mode-paint').addEventListener('click', () => this.setMode('paint'));
        document.getElementById('mode-pattern').addEventListener('click', () => this.setMode('pattern'));
        document.getElementById('mode-code').addEventListener('click', () => this.setMode('code'));
    }

    setMode(mode, fromServer = false) {
        this.mode = mode;

        // Update mode toggle buttons
        document.getElementById('mode-paint').classList.toggle('active', mode === 'paint');
        document.getElementById('mode-pattern').classList.toggle('active', mode === 'pattern');
        document.getElementById('mode-code').classList.toggle('active', mode === 'code');

        // Show/hide main content areas
        const showPreview = mode === 'pattern' || mode === 'code';
        document.getElementById('canvas-container').classList.toggle('hidden', mode !== 'paint');
        document.getElementById('content-area').classList.toggle('hidden', !showPreview);
        document.getElementById('content-area').classList.toggle('code-layout', mode === 'code');
        document.getElementById('code-container').classList.toggle('hidden', mode !== 'code');

        // Show/hide control sections
        document.getElementById('paint-controls').classList.toggle('hidden', mode !== 'paint');
        document.getElementById('pattern-controls').classList.toggle('hidden', mode !== 'pattern');
        document.getElementById('code-controls').classList.toggle('hidden', mode !== 'code');

        // Recalculate canvas size when switching to paint mode
        if (mode === 'paint') {
            requestAnimationFrame(() => this.updateCanvasSize());
        } else {
            requestAnimationFrame(() => this.updatePreviewCanvasSize());
        }

        // Refresh CodeMirror when code tab becomes visible
        if (mode === 'code') {
            if (!this.codeTemplateLoaded) {
                this.sendMessage({ type: 'get_code_template' });
            }
            requestAnimationFrame(() => this.codeMirror.refresh());
        }

        // Notify server — but skip if this was triggered by server to avoid feedback loop
        if (!fromServer) {
            const serverMode = mode === 'code' ? 'pattern' : mode;
            this.sendMessage({ type: 'set_mode', mode: serverMode });
        }

        this.refreshSavedItems();
    }

    setupControls() {
        // Color picker
        const swatches = document.querySelectorAll('.color-swatch');
        swatches.forEach((swatch, index) => {
            if (index === 1) swatch.classList.add('selected');  // default to white
            swatch.addEventListener('click', () => {
                swatches.forEach(s => s.classList.remove('selected'));
                swatch.classList.add('selected');
                this.color = swatch.dataset.color.split(',').map(Number);
                this.updateBrushPreview();
            });
        });

        this.setupBrushControls();

        // Decay rate
        const decayInput = document.getElementById('decay-rate');
        const decayLabel = document.getElementById('decay-label');
        decayInput.addEventListener('input', () => {
            const rate = parseFloat(decayInput.value) / 10;
            this.decayRate = rate;
            decayLabel.textContent = rate.toFixed(1);
        });

        // Clear button
        document.getElementById('clear-btn').addEventListener('click', () => {
            this.clearCanvas();
        });

        // Undo/Redo buttons
        document.getElementById('undo-btn').addEventListener('click', () => {
            this.undo();
        });
        document.getElementById('redo-btn').addEventListener('click', () => {
            this.redo();
        });
        this.updateUndoRedoButtons();

        this.setupUserPicker();

        document.getElementById('save-state-btn').addEventListener('click', () => {
            this.saveCurrentState();
        });

        // Drawer select
        document.getElementById('drawer-select').addEventListener('change', (e) => {
            const drawerName = e.target.value;
            if (drawerName) {
                this.sendMessage({ type: 'set_drawer', drawer: drawerName });
            }
        });

        // Randomize button
        document.getElementById('randomize-btn').addEventListener('click', () => {
            const seed = this.nextRandomizeSeed;
            this.lastRandomizeSeed = seed;
            this.nextRandomizeSeed += 1;
            this.sendMessage({ type: 'randomize_drawer', seed: seed });
        });

        // Palette slider
        const paletteSlider = document.getElementById('palette-slider');
        const paletteLabel = document.getElementById('palette-label');
        paletteSlider.addEventListener('input', () => {
            const index = parseInt(paletteSlider.value);
            paletteLabel.textContent = index;
            this.sendMessage({ type: 'set_palette', index: index });
        });

        // Code editor (CodeMirror)
        this.codeTemplateLoaded = false;
        this.codeMirror = CodeMirror.fromTextArea(document.getElementById('code-editor'), {
            mode: 'python',
            theme: 'material-darker',
            lineNumbers: true,
            indentUnit: 4,
            tabSize: 4,
            indentWithTabs: false,
            lineWrapping: false,
            extraKeys: {
                'Cmd-Enter': () => this.submitCode(),
                'Ctrl-Enter': () => this.submitCode(),
            },
        });

        // Run button
        document.getElementById('run-code-btn').addEventListener('click', () => {
            this.submitCode();
        });

        // Stop button
        document.getElementById('stop-code-btn').addEventListener('click', () => {
            this.stopCode();
        });

        // Clear button
        document.getElementById('clear-code-btn').addEventListener('click', () => {
            this.clearCode();
        });

        // Code palette slider
        const codePaletteSlider = document.getElementById('code-palette-slider');
        const codePaletteLabel = document.getElementById('code-palette-label');
        codePaletteSlider.addEventListener('input', () => {
            const index = parseInt(codePaletteSlider.value);
            codePaletteLabel.textContent = index;
            this.sendMessage({ type: 'set_palette', index: index });
        });
    }

    setupBrushControls() {
        const shapeSelect = document.getElementById('brush-shape');
        const widthInput = document.getElementById('brush-width');
        const widthLabel = document.getElementById('brush-width-label');
        const heightInput = document.getElementById('brush-height');
        const heightLabel = document.getElementById('brush-height-label');
        const rotationInput = document.getElementById('brush-rotation');
        const rotationLabel = document.getElementById('brush-rotation-label');

        shapeSelect.addEventListener('change', () => {
            this.brushShape = shapeSelect.value;
            this.updateBrushPreview();
        });
        widthInput.addEventListener('input', () => {
            this.brushWidth = parseInt(widthInput.value);
            this.radius = Math.max(this.brushWidth, this.brushHeight);
            widthLabel.textContent = this.brushWidth;
            this.updateBrushPreview();
        });
        heightInput.addEventListener('input', () => {
            this.brushHeight = parseInt(heightInput.value);
            this.radius = Math.max(this.brushWidth, this.brushHeight);
            heightLabel.textContent = this.brushHeight;
            this.updateBrushPreview();
        });
        rotationInput.addEventListener('input', () => {
            this.brushRotation = parseInt(rotationInput.value);
            rotationLabel.textContent = this.brushRotation;
            this.updateBrushPreview();
        });

        this.syncBrushControls();
    }

    getBrushSettings() {
        return {
            shape: this.brushShape,
            width: this.brushWidth,
            height: this.brushHeight,
            rotation: this.brushRotation,
        };
    }

    syncBrushControls() {
        document.getElementById('brush-shape').value = this.brushShape;
        document.getElementById('brush-width').value = this.brushWidth;
        document.getElementById('brush-width-label').textContent = this.brushWidth;
        document.getElementById('brush-height').value = this.brushHeight;
        document.getElementById('brush-height-label').textContent = this.brushHeight;
        document.getElementById('brush-rotation').value = this.brushRotation;
        document.getElementById('brush-rotation-label').textContent = this.brushRotation;
        this.updateBrushPreview();
    }

    updateBrushPreview() {
        const preview = document.getElementById('brush-preview');
        if (!preview) return;

        const ctx = preview.getContext('2d');
        const size = preview.width;
        ctx.clearRect(0, 0, size, size);
        ctx.fillStyle = '#111125';
        ctx.fillRect(0, 0, size, size);
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.12)';
        ctx.lineWidth = 1;
        for (let i = 0; i <= size; i += 12) {
            ctx.beginPath();
            ctx.moveTo(i + 0.5, 0);
            ctx.lineTo(i + 0.5, size);
            ctx.moveTo(0, i + 0.5);
            ctx.lineTo(size, i + 0.5);
            ctx.stroke();
        }

        const scale = size / 18;
        const cx = size / 2;
        const cy = size / 2;
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(this.brushRotation * Math.PI / 180);
        ctx.fillStyle = `rgb(${this.color[0]}, ${this.color[1]}, ${this.color[2]})`;
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 2;

        const width = Math.max(1, this.brushWidth) * scale;
        const height = Math.max(1, this.brushHeight) * scale;
        if (this.brushShape === 'rectangle') {
            ctx.fillRect(-width / 2, -height / 2, width, height);
            ctx.strokeRect(-width / 2, -height / 2, width, height);
        } else if (this.brushShape === 'triangle') {
            ctx.beginPath();
            ctx.moveTo(0, -height / 2);
            ctx.lineTo(width / 2, height / 2);
            ctx.lineTo(-width / 2, height / 2);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
        } else {
            ctx.beginPath();
            ctx.ellipse(0, 0, width / 2, height / 2, 0, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
        }
        ctx.restore();
    }

    setupUserPicker() {
        const userSelect = document.getElementById('user-select');
        const prompt = document.getElementById('user-prompt');
        const promptSelect = document.getElementById('user-prompt-select');
        const promptSave = document.getElementById('user-prompt-save');

        promptSelect.innerHTML = userSelect.innerHTML;
        this.setCurrentUser(this.currentUser, { persist: false, refresh: false });

        userSelect.addEventListener('change', (e) => {
            this.setCurrentUser(e.target.value, { persist: true, refresh: true });
        });

        promptSave.addEventListener('click', () => {
            this.setCurrentUser(promptSelect.value, { persist: true, refresh: true });
            prompt.classList.add('hidden');
        });

        promptSelect.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                promptSave.click();
            }
        });

        if (!this.storedUser) {
            prompt.classList.remove('hidden');
            requestAnimationFrame(() => promptSelect.focus());
        }
    }

    setCurrentUser(user, options = {}) {
        if (!this.userOptions.includes(user)) {
            return;
        }

        const persist = options.persist !== false;
        const refresh = options.refresh !== false;
        this.currentUser = user;
        document.getElementById('user-select').value = user;
        document.getElementById('user-prompt-select').value = user;

        if (persist) {
            this.storeUser(user);
            this.storedUser = user;
        }
        if (refresh) {
            this.refreshSavedItems();
        }
    }

    updatePaletteSlider(index, count) {
        console.log('updatePaletteSlider called:', index, count);
        const slider = document.getElementById('palette-slider');
        const label = document.getElementById('palette-label');
        const codeSlider = document.getElementById('code-palette-slider');
        const codeLabel = document.getElementById('code-palette-label');
        if (count !== undefined) {
            slider.max = count - 1;
            codeSlider.max = count - 1;
        }
        slider.value = index;
        label.textContent = index;
        codeSlider.value = index;
        codeLabel.textContent = index;
    }

    populateDrawerSelect(drawers) {
        const select = document.getElementById('drawer-select');
        select.innerHTML = '<option value="">-- Select Pattern --</option>';

        drawers.forEach(drawer => {
            const option = document.createElement('option');
            option.value = drawer.name;
            option.textContent = drawer.name;
            select.appendChild(option);
        });

        this.drawers = drawers;
    }

    updateDrawerSettings(settings) {
        const container = document.getElementById('drawer-settings');
        container.innerHTML = '';

        for (const [key, info] of Object.entries(settings)) {
            const group = document.createElement('div');
            group.className = 'control-group';

            const label = document.createElement('label');
            const labelSpan = document.createElement('span');
            labelSpan.id = `setting-${key}-label`;
            labelSpan.textContent = info.value;
            label.textContent = `${key}: `;
            label.appendChild(labelSpan);

            const input = document.createElement('input');
            input.type = 'range';
            input.min = info.min;
            input.max = info.max;
            input.value = info.value;
            input.dataset.setting = key;

            input.addEventListener('input', () => {
                labelSpan.textContent = input.value;
                this.sendMessage({
                    type: 'set_drawer_settings',
                    settings: { [key]: parseInt(input.value) }
                });
            });

            group.appendChild(label);
            group.appendChild(input);
            container.appendChild(group);
        }
    }

    startRenderLoop() {
        const render = (timestamp) => {
            if (this.lastFrameTime === 0) {
                this.lastFrameTime = timestamp;
            }

            const deltaTime = (timestamp - this.lastFrameTime) / 1000;
            this.lastFrameTime = timestamp;

            // Only process in paint mode
            if (this.mode === 'paint') {
                // Apply fade to float buffer if decay rate > 0
                if (this.decayRate > 0 && this.floatBuffer) {
                    const decayMultiplier = Math.exp(-this.decayRate * deltaTime * 0.2);
                    for (let i = 0; i < this.floatBuffer.length; i++) {
                        this.floatBuffer[i] *= decayMultiplier;
                    }
                }

                // Render float buffer to canvas
                this.renderBufferToCanvas();

                // Send canvas frame to server at ~20fps
                this.frameSendCounter = (this.frameSendCounter || 0) + 1;
                if (this.frameSendCounter >= 3) {
                    this.frameSendCounter = 0;
                    this.sendCanvasFrame();
                }
            }

            requestAnimationFrame(render);
        };

        requestAnimationFrame(render);
    }

    renderBufferToCanvas() {
        if (!this.floatBuffer) return;

        const imageData = this.ctx.createImageData(this.canvas.width, this.canvas.height);
        const data = imageData.data;

        for (let my = 0; my < this.matrixHeight; my++) {
            for (let mx = 0; mx < this.matrixWidth; mx++) {
                const bufIdx = (my * this.matrixWidth + mx) * 3;
                const r = Math.round(Math.min(255, Math.max(0, this.floatBuffer[bufIdx])));
                const g = Math.round(Math.min(255, Math.max(0, this.floatBuffer[bufIdx + 1])));
                const b = Math.round(Math.min(255, Math.max(0, this.floatBuffer[bufIdx + 2])));

                for (let sy = 0; sy < this.scale; sy++) {
                    for (let sx = 0; sx < this.scale; sx++) {
                        const canvasX = mx * this.scale + sx;
                        const canvasY = my * this.scale + sy;
                        const canvasIdx = (canvasY * this.canvas.width + canvasX) * 4;
                        data[canvasIdx] = r;
                        data[canvasIdx + 1] = g;
                        data[canvasIdx + 2] = b;
                        data[canvasIdx + 3] = 255;
                    }
                }
            }
        }

        this.ctx.putImageData(imageData, 0, 0);

        // Draw pixel grid lines
        if (this.scale >= 4) {
            this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.1)';
            this.ctx.lineWidth = 1;
            this.ctx.beginPath();
            for (let x = 0; x <= this.matrixWidth; x++) {
                const px = x * this.scale + 0.5;
                this.ctx.moveTo(px, 0);
                this.ctx.lineTo(px, this.canvas.height);
            }
            for (let y = 0; y <= this.matrixHeight; y++) {
                const py = y * this.scale + 0.5;
                this.ctx.moveTo(0, py);
                this.ctx.lineTo(this.canvas.width, py);
            }
            this.ctx.stroke();
        }
    }

    sendCanvasFrame() {
        if (!this.ws || this.ws.readyState !== WebSocket.OPEN || !this.floatBuffer) return;
        if (this.mode !== 'paint') return;

        const frameData = new Uint8Array(this.matrixWidth * this.matrixHeight * 3);

        for (let i = 0; i < this.floatBuffer.length; i++) {
            frameData[i] = Math.round(Math.min(255, Math.max(0, this.floatBuffer[i])));
        }

        this.ws.send(frameData.buffer);
    }

    connect() {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/ws`;

        this.updateStatus('Connecting...', '');
        this.ws = new WebSocket(wsUrl);

        this.ws.onopen = () => {
            this.updateStatus('Connected', 'connected');
        };

        this.ws.onclose = () => {
            this.updateStatus('Disconnected', 'error');
            setTimeout(() => this.connect(), 2000);
        };

        this.ws.onerror = () => {
            this.updateStatus('Error', 'error');
        };

        this.ws.binaryType = 'arraybuffer';
        this.ws.onmessage = (event) => {
            if (event.data instanceof ArrayBuffer) {
                this.handlePreviewFrame(event.data);
            } else {
                this.handleMessage(JSON.parse(event.data));
            }
        };
    }

    handleMessage(msg) {
        console.log('Received message:', msg);
        switch (msg.type) {
            case 'config':
                this.matrixWidth = msg.width;
                this.matrixHeight = msg.height;
                this.initFloatBuffer(msg.paint_frame);
                this.updateCanvasSize();
                this.updatePreviewCanvasSize();
                document.getElementById('matrix-info').textContent =
                    `Matrix: ${msg.width}x${msg.height}`;

                // Handle initial mode and drawers
                if (msg.mode) {
                    this.setMode(msg.mode, true);
                }
                if (msg.drawers) {
                    this.populateDrawerSelect(msg.drawers);
                }
                if (msg.active_drawer) {
                    document.getElementById('drawer-select').value = msg.active_drawer;
                    document.getElementById('current-pattern-name').textContent = msg.active_drawer;
                    // Find drawer settings
                    const drawer = msg.drawers?.find(d => d.name === msg.active_drawer);
                    if (drawer) {
                        this.updateDrawerSettings(drawer.settings);
                    }
                }
                if (msg.palette_index !== undefined) {
                    this.updatePaletteSlider(msg.palette_index, msg.palette_count);
                }
                break;

            case 'status':
                document.getElementById('fps-display').textContent = `FPS: ${msg.fps}`;
                if (msg.drawer) {
                    document.getElementById('current-pattern-name').textContent = msg.drawer;
                }
                break;

            case 'mode_changed':
                // Server only knows paint/pattern — don't override if we're in code mode
                if (this.mode !== 'code') {
                    this.setMode(msg.mode, true);
                }
                break;

            case 'drawer_changed':
                document.getElementById('drawer-select').value = msg.drawer;
                document.getElementById('current-pattern-name').textContent = msg.drawer;
                if (msg.settings) {
                    this.updateDrawerSettings(msg.settings);
                }
                if (msg.palette_index !== undefined) {
                    this.updatePaletteSlider(msg.palette_index);
                }
                if (msg.randomize_seed !== undefined && msg.randomize_seed !== null) {
                    this.lastRandomizeSeed = msg.randomize_seed;
                }
                break;

            case 'auto_rotated':
                document.getElementById('drawer-select').value = msg.drawer;
                document.getElementById('current-pattern-name').textContent = msg.drawer;
                if (msg.settings) {
                    this.updateDrawerSettings(msg.settings);
                }
                if (msg.palette_index !== undefined) {
                    this.updatePaletteSlider(msg.palette_index);
                }
                break;

            case 'drawers_list':
                this.populateDrawerSelect(msg.drawers);
                break;

            case 'code_result':
                this.handleCodeResult(msg);
                break;

            case 'code_template':
                this.handleCodeTemplate(msg);
                break;
        }
    }

    sendMessage(msg) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(msg));
        }
    }

    updateStatus(text, className) {
        const status = document.getElementById('status');
        status.textContent = text;
        status.className = 'status ' + className;
    }

    getCanvasPos(event) {
        const rect = this.canvas.getBoundingClientRect();
        const x = (event.clientX - rect.left) / rect.width;
        const y = (event.clientY - rect.top) / rect.height;
        return { x: Math.max(0, Math.min(1, x)), y: Math.max(0, Math.min(1, y)) };
    }

    handlePointerStart(event) {
        if (this.mode !== 'paint') return;
        this.isDrawing = true;
        const pos = this.getCanvasPos(event);
        this.lastPos = pos;

        // Save buffer snapshot for undo before the stroke begins
        this.pushUndoSnapshot();

        // Begin tracking stroke metadata
        this.currentStroke = {
            color: [...this.color],
            brush: this.getBrushSettings(),
            points: [{ x: pos.x, y: pos.y }]
        };

        this.drawPointToBuffer(pos.x, pos.y);
    }

    handlePointerMove(event) {
        if (!this.isDrawing || this.mode !== 'paint') return;
        const pos = this.getCanvasPos(event);
        if (this.lastPos) {
            this.drawLineToBuffer(this.lastPos.x, this.lastPos.y, pos.x, pos.y);
        }
        this.lastPos = pos;

        // Track stroke path
        if (this.currentStroke) {
            this.currentStroke.points.push({ x: pos.x, y: pos.y });
        }
    }

    handlePointerEnd() {
        if (this.isDrawing && this.currentStroke) {
            // Save completed stroke metadata
            this.strokeHistory.push(this.currentStroke);
            this.currentStroke = null;

            // New stroke clears redo stack
            this.redoStack = [];
            this.updateUndoRedoButtons();
        }
        this.isDrawing = false;
        this.lastPos = null;
    }

    setPixel(mx, my) {
        if (mx < 0 || mx >= this.matrixWidth || my < 0 || my >= this.matrixHeight) return;
        const idx = (my * this.matrixWidth + mx) * 3;
        this.floatBuffer[idx] = this.color[0];
        this.floatBuffer[idx + 1] = this.color[1];
        this.floatBuffer[idx + 2] = this.color[2];
    }

    drawPointToBuffer(x, y) {
        if (!this.floatBuffer) return;

        const cx = x * this.matrixWidth;
        const cy = y * this.matrixHeight;

        this.stampBrushAt(cx, cy);
    }

    drawLineToBuffer(x1, y1, x2, y2) {
        if (!this.floatBuffer) return;

        const mx1 = x1 * this.matrixWidth;
        const my1 = y1 * this.matrixHeight;
        const mx2 = x2 * this.matrixWidth;
        const my2 = y2 * this.matrixHeight;

        const dx = mx2 - mx1;
        const dy = my2 - my1;
        const dist = Math.sqrt(dx * dx + dy * dy);
        const steps = Math.max(1, Math.ceil(dist * 2));

        for (let i = 0; i <= steps; i++) {
            const t = i / steps;
            const cx = mx1 + dx * t;
            const cy = my1 + dy * t;

            this.stampBrushAt(cx, cy);
        }
    }

    stampBrushAt(cx, cy) {
        const width = Math.max(1, this.brushWidth);
        const height = Math.max(1, this.brushHeight);
        const halfDiagonal = Math.ceil(Math.sqrt(width * width + height * height) / 2) + 1;
        const minX = Math.max(0, Math.floor(cx - halfDiagonal));
        const maxX = Math.min(this.matrixWidth - 1, Math.ceil(cx + halfDiagonal));
        const minY = Math.max(0, Math.floor(cy - halfDiagonal));
        const maxY = Math.min(this.matrixHeight - 1, Math.ceil(cy + halfDiagonal));

        for (let my = minY; my <= maxY; my += 1) {
            for (let mx = minX; mx <= maxX; mx += 1) {
                if (this.brushContainsPixel(mx + 0.5, my + 0.5, cx, cy)) {
                    this.setPixel(mx, my);
                }
            }
        }
    }

    brushContainsPixel(px, py, cx, cy) {
        if (this.brushWidth <= 1 && this.brushHeight <= 1) {
            return Math.floor(px) === Math.floor(cx) && Math.floor(py) === Math.floor(cy);
        }

        const angle = -this.brushRotation * Math.PI / 180;
        const dx = px - cx;
        const dy = py - cy;
        const localX = dx * Math.cos(angle) - dy * Math.sin(angle);
        const localY = dx * Math.sin(angle) + dy * Math.cos(angle);
        const halfWidth = Math.max(0.5, this.brushWidth / 2);
        const halfHeight = Math.max(0.5, this.brushHeight / 2);

        if (this.brushShape === 'rectangle') {
            return Math.abs(localX) <= halfWidth && Math.abs(localY) <= halfHeight;
        }

        if (this.brushShape === 'triangle') {
            const topY = -halfHeight;
            const bottomY = halfHeight;
            if (localY < topY || localY > bottomY) {
                return false;
            }
            const rowProgress = (localY - topY) / Math.max(1, bottomY - topY);
            const allowedHalfWidth = halfWidth * rowProgress;
            return Math.abs(localX) <= allowedHalfWidth;
        }

        const nx = localX / halfWidth;
        const ny = localY / halfHeight;
        return nx * nx + ny * ny <= 1;
    }

    clearCanvas() {
        if (this.floatBuffer) {
            // Save snapshot so clear is undoable
            this.pushUndoSnapshot();
            this.redoStack = [];

            this.floatBuffer.fill(0);
        }
        this.renderBufferToCanvas();
        this.sendMessage({ type: 'clear_canvas' });
        this.updateUndoRedoButtons();
    }

    // --- Undo/Redo ---

    pushUndoSnapshot() {
        if (!this.floatBuffer) return;
        this.undoStack.push(new Float32Array(this.floatBuffer));
        if (this.undoStack.length > this.maxUndoLevels) {
            this.undoStack.shift();
        }
    }

    undo() {
        if (this.undoStack.length === 0 || !this.floatBuffer) return;

        // Save current state to redo stack
        this.redoStack.push(new Float32Array(this.floatBuffer));

        // Restore previous state
        const snapshot = this.undoStack.pop();
        this.floatBuffer.set(snapshot);
        this.renderBufferToCanvas();
        this.sendCanvasFrame();
        this.updateUndoRedoButtons();
    }

    redo() {
        if (this.redoStack.length === 0 || !this.floatBuffer) return;

        // Save current state to undo stack
        this.undoStack.push(new Float32Array(this.floatBuffer));

        // Restore redo state
        const snapshot = this.redoStack.pop();
        this.floatBuffer.set(snapshot);
        this.renderBufferToCanvas();
        this.sendCanvasFrame();
        this.updateUndoRedoButtons();
    }

    updateUndoRedoButtons() {
        const undoBtn = document.getElementById('undo-btn');
        const redoBtn = document.getElementById('redo-btn');
        if (undoBtn) undoBtn.disabled = this.undoStack.length === 0;
        if (redoBtn) redoBtn.disabled = this.redoStack.length === 0;
    }

    // --- Saved States ---

    getCurrentTab() {
        return this.mode === 'code' ? 'code' : this.mode;
    }

    getPatternSettingsPayload() {
        const settings = {};
        document.querySelectorAll('#drawer-settings input[data-setting]').forEach((input) => {
            settings[input.dataset.setting] = Number(input.value);
        });
        return settings;
    }

    buildSavePayload() {
        const tab = this.getCurrentTab();
        if (tab === 'paint') {
            return {
                width: this.matrixWidth,
                height: this.matrixHeight,
                pixels: Array.from(this.floatBuffer || [], (value) => Math.round(value * 1000) / 1000),
                stroke_history: this.strokeHistory,
                color: this.color,
                radius: this.radius,
                brush: this.getBrushSettings(),
                decay_rate: this.decayRate,
            };
        }

        if (tab === 'pattern') {
            return {
                drawer: document.getElementById('drawer-select').value,
                settings: this.getPatternSettingsPayload(),
                palette_index: Number(document.getElementById('palette-slider').value),
            };
        }

        return {
            code: this.codeMirror.getValue(),
            palette_index: Number(document.getElementById('code-palette-slider').value),
        };
    }

    buildSaveMetadata() {
        if (this.getCurrentTab() !== 'pattern') {
            return {};
        }
        if (this.lastRandomizeSeed === null) {
            this.lastRandomizeSeed = this.nextRandomizeSeed;
            this.nextRandomizeSeed += 1;
        }
        return { randomize_seed: this.lastRandomizeSeed };
    }

    async saveCurrentState() {
        const saveBtn = document.getElementById('save-state-btn');
        const nameInput = document.getElementById('save-name-input');
        const saveName = nameInput.value.trim();
        if (!saveName) {
            nameInput.reportValidity();
            nameInput.focus();
            return;
        }

        const originalText = saveBtn.textContent;
        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving';

        try {
            const response = await fetch('/api/saves', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    user: this.currentUser,
                    tab: this.getCurrentTab(),
                    name: saveName,
                    metadata: this.buildSaveMetadata(),
                    payload: this.buildSavePayload(),
                }),
            });
            if (!response.ok) {
                throw new Error(await response.text());
            }
            await this.refreshSavedItems();
            nameInput.value = '';
            saveBtn.textContent = 'Saved';
            setTimeout(() => { saveBtn.textContent = originalText; }, 700);
        } catch (error) {
            console.error('Save failed:', error);
            saveBtn.textContent = 'Error';
            setTimeout(() => { saveBtn.textContent = originalText; }, 1200);
        } finally {
            saveBtn.disabled = false;
        }
    }

    async refreshSavedItems() {
        const listEl = document.getElementById('saved-list');
        if (!listEl) return;

        listEl.innerHTML = '<span class="saved-empty">Loading</span>';
        const params = new URLSearchParams({
            user: this.currentUser,
            tab: this.getCurrentTab(),
        });

        try {
            const response = await fetch(`/api/saves?${params.toString()}`);
            if (!response.ok) {
                throw new Error(await response.text());
            }
            const data = await response.json();
            this.savedItems = data.items || [];
            this.renderSavedItems();
        } catch (error) {
            console.error('Saved item refresh failed:', error);
            listEl.innerHTML = '<span class="saved-error">Unavailable</span>';
        }
    }

    renderSavedItems() {
        const listEl = document.getElementById('saved-list');
        listEl.innerHTML = '';

        if (this.savedItems.length === 0) {
            listEl.innerHTML = '<span class="saved-empty">No saves</span>';
            return;
        }

        this.savedItems.forEach((item) => {
            const row = document.createElement('div');
            row.className = 'saved-item';

            const meta = document.createElement('span');
            meta.className = 'saved-meta';
            meta.textContent = `${item.name || 'Untitled'} · ${item.user} · ${this.formatSavedDate(item.datetime)}`;

            const loadBtn = document.createElement('button');
            loadBtn.className = 'btn btn-load';
            loadBtn.textContent = 'Load';
            loadBtn.addEventListener('click', () => this.loadSavedItem(item));

            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'btn btn-delete';
            deleteBtn.textContent = 'X';
            deleteBtn.title = 'Delete save';
            deleteBtn.addEventListener('click', () => this.deleteSavedItem(item));

            const actions = document.createElement('div');
            actions.className = 'saved-actions';
            actions.appendChild(loadBtn);
            actions.appendChild(deleteBtn);

            row.appendChild(meta);
            row.appendChild(actions);
            listEl.appendChild(row);
        });
    }

    async deleteSavedItem(item) {
        const name = item.name || 'Untitled';
        if (!confirm(`Delete "${name}"?`)) {
            return;
        }

        try {
            const response = await fetch(`/api/saves/${encodeURIComponent(item.id)}`, {
                method: 'DELETE',
            });
            if (!response.ok) {
                throw new Error(await response.text());
            }
            await this.refreshSavedItems();
        } catch (error) {
            console.error('Delete failed:', error);
            alert('Delete failed.');
        }
    }

    formatSavedDate(value) {
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return value || '';
        return date.toLocaleString([], {
            weekday: 'short',
            month: 'short',
            day: 'numeric',
            hour: 'numeric',
            minute: '2-digit',
        });
    }

    loadSavedItem(item) {
        if (!item || !item.payload) return;
        if (item.tab === 'paint') {
            this.loadPaintState(item.payload);
        } else if (item.tab === 'pattern') {
            const metadata = item.metadata || {};
            if (metadata.randomize_seed === undefined) {
                metadata.randomize_seed = this.seedForSavedPattern(item);
            }
            this.lastRandomizeSeed = metadata.randomize_seed;
            this.loadPatternState(item.payload, metadata);
        } else if (item.tab === 'code') {
            this.loadCodeState(item.payload);
        }
    }

    seedForSavedPattern(item) {
        const key = JSON.stringify({
            id: item.id || '',
            name: item.name || '',
            payload: item.payload || {},
        });
        let hash = 2166136261;
        for (let i = 0; i < key.length; i += 1) {
            hash ^= key.charCodeAt(i);
            hash = Math.imul(hash, 16777619);
        }
        return hash >>> 0;
    }

    loadPaintState(payload) {
        if (payload.width !== this.matrixWidth || payload.height !== this.matrixHeight) {
            alert('Saved paint dimensions do not match this matrix.');
            return;
        }

        const expectedLength = this.matrixWidth * this.matrixHeight * 3;
        if (!Array.isArray(payload.pixels) || payload.pixels.length !== expectedLength) {
            alert('Saved paint pixels are invalid.');
            return;
        }

        this.floatBuffer = new Float32Array(payload.pixels);
        this.undoStack = [];
        this.redoStack = [];
        this.strokeHistory = Array.isArray(payload.stroke_history) ? payload.stroke_history : [];
        this.color = Array.isArray(payload.color) ? payload.color : this.color;
        this.applyBrushPayload(payload.brush, payload.radius);
        this.decayRate = Number(payload.decay_rate || 0);

        this.syncBrushControls();
        document.getElementById('decay-rate').value = Math.round(this.decayRate * 10);
        document.getElementById('decay-label').textContent = this.decayRate.toFixed(1);
        this.selectColorSwatch(this.color);
        this.renderBufferToCanvas();
        this.sendCanvasFrame();
        this.updateUndoRedoButtons();
    }

    applyBrushPayload(brush, legacyRadius) {
        if (brush && typeof brush === 'object') {
            const shapeAliases = { circle: 'oval', square: 'rectangle' };
            const shape = shapeAliases[brush.shape] || brush.shape;
            this.brushShape = ['oval', 'rectangle', 'triangle'].includes(shape) ? shape : 'oval';
            this.brushWidth = this.clampBrushSize(brush.width);
            this.brushHeight = this.clampBrushSize(brush.height);
            this.brushRotation = this.clampRotation(brush.rotation);
            this.radius = Math.max(this.brushWidth, this.brushHeight);
            return;
        }

        const radius = this.clampBrushSize(legacyRadius || this.radius);
        this.brushShape = 'oval';
        this.brushWidth = radius;
        this.brushHeight = radius;
        this.brushRotation = 0;
        this.radius = radius;
    }

    clampBrushSize(value) {
        const parsed = Number(value);
        if (!Number.isFinite(parsed)) return 1;
        return Math.max(1, Math.min(32, Math.round(parsed)));
    }

    clampRotation(value) {
        const parsed = Number(value);
        if (!Number.isFinite(parsed)) return 0;
        return ((Math.round(parsed) % 360) + 360) % 360;
    }

    selectColorSwatch(color) {
        const target = color.join(',');
        document.querySelectorAll('.color-swatch').forEach((swatch) => {
            swatch.classList.toggle('selected', swatch.dataset.color === target);
        });
        this.updateBrushPreview();
    }

    loadPatternState(payload, metadata = {}) {
        if (payload.drawer) {
            document.getElementById('drawer-select').value = payload.drawer;
            document.getElementById('current-pattern-name').textContent = payload.drawer;
        }
        if (payload.palette_index !== undefined) {
            this.updatePaletteSlider(payload.palette_index);
        }
        if (payload.settings) {
            setTimeout(() => this.applyPatternSettingsToControls(payload.settings), 100);
        }
        this.sendMessage({
            type: 'load_pattern_state',
            drawer: payload.drawer,
            settings: payload.settings || {},
            palette_index: payload.palette_index,
            seed: metadata.randomize_seed,
        });
    }

    applyPatternSettingsToControls(settings) {
        Object.entries(settings).forEach(([key, value]) => {
            const input = document.querySelector(`#drawer-settings input[data-setting="${key}"]`);
            const label = document.getElementById(`setting-${key}-label`);
            if (input) input.value = value;
            if (label) label.textContent = value;
        });
    }

    loadCodeState(payload) {
        this.setMode('code');
        this.codeMirror.setValue(payload.code || '');
        this.codeTemplateLoaded = true;
        if (payload.palette_index !== undefined) {
            this.updatePaletteSlider(payload.palette_index);
            this.sendMessage({ type: 'set_palette', index: payload.palette_index });
        }
        this.codeMirror.focus();
    }

    // --- Preview Canvas ---

    setupPreviewCanvas() {
        this.previewCanvas = document.getElementById('preview-canvas');
        this.previewCtx = this.previewCanvas.getContext('2d');
        this.updatePreviewCanvasSize();
    }

    updatePreviewCanvasSize() {
        const container = document.getElementById('preview-container');
        const label = document.getElementById('preview-label');
        const labelWidth = label && !label.classList.contains('hidden') ? label.offsetWidth : 0;
        const maxWidth = Math.max(1, container.clientWidth - labelWidth - 24);
        const maxHeight = Math.max(1, container.clientHeight - 16);
        if (maxWidth <= 0 || maxHeight <= 0) return;

        const scaleX = maxWidth / this.matrixWidth;
        const scaleY = maxHeight / this.matrixHeight;
        const previewScale = Math.max(1, Math.floor(Math.min(scaleX, scaleY)));
        this.previewCanvas.width = this.matrixWidth * previewScale;
        this.previewCanvas.height = this.matrixHeight * previewScale;
        this.previewScale = previewScale;
    }

    handlePreviewFrame(buffer) {
        if (!this.previewCtx) return;

        const data = new Uint8Array(buffer);
        const expectedSize = this.matrixWidth * this.matrixHeight * 3;
        if (data.length !== expectedSize) return;

        const scale = this.previewScale;
        const imageData = this.previewCtx.createImageData(
            this.previewCanvas.width, this.previewCanvas.height
        );
        const pixels = imageData.data;

        for (let my = 0; my < this.matrixHeight; my++) {
            for (let mx = 0; mx < this.matrixWidth; mx++) {
                const srcIdx = (my * this.matrixWidth + mx) * 3;
                const r = data[srcIdx];
                const g = data[srcIdx + 1];
                const b = data[srcIdx + 2];

                for (let sy = 0; sy < scale; sy++) {
                    for (let sx = 0; sx < scale; sx++) {
                        const cx = mx * scale + sx;
                        const cy = my * scale + sy;
                        const dstIdx = (cy * this.previewCanvas.width + cx) * 4;
                        pixels[dstIdx] = r;
                        pixels[dstIdx + 1] = g;
                        pixels[dstIdx + 2] = b;
                        pixels[dstIdx + 3] = 255;
                    }
                }
            }
        }

        this.previewCtx.putImageData(imageData, 0, 0);
    }

    // --- Code Editor ---

    submitCode() {
        const code = this.codeMirror.getValue();
        if (!code.trim()) return;

        const errorEl = document.getElementById('code-error');
        errorEl.classList.add('hidden');
        errorEl.textContent = '';

        // Disable run button while submitting
        const runBtn = document.getElementById('run-code-btn');
        runBtn.disabled = true;
        runBtn.textContent = '... Running';

        this.sendMessage({ type: 'submit_code', code: code });
    }

    handleCodeResult(msg) {
        const runBtn = document.getElementById('run-code-btn');
        const stopBtn = document.getElementById('stop-code-btn');
        runBtn.disabled = false;
        runBtn.textContent = '\u25B6 Run';

        const errorEl = document.getElementById('code-error');
        if (msg.success) {
            errorEl.classList.add('hidden');
            stopBtn.disabled = false;
            // Brief green flash on run button
            runBtn.style.background = '#0a7e35';
            setTimeout(() => { runBtn.style.background = ''; }, 600);
        } else {
            errorEl.textContent = msg.error;
            errorEl.classList.remove('hidden');
        }
    }

    stopCode() {
        this.sendMessage({ type: 'stop_code' });
        const stopBtn = document.getElementById('stop-code-btn');
        stopBtn.disabled = true;
    }

    clearCode() {
        this.codeMirror.setValue('');
        const errorEl = document.getElementById('code-error');
        errorEl.classList.add('hidden');
        errorEl.textContent = '';
        this.codeMirror.focus();
    }

    handleCodeTemplate(msg) {
        if (!this.codeTemplateLoaded && this.codeMirror.getValue() === '') {
            this.codeMirror.setValue(msg.code);
            this.codeTemplateLoaded = true;
        }
    }

    setupKeyboardShortcuts() {
        document.addEventListener('keydown', (e) => {
            if (this.mode !== 'paint') return;

            const isCtrlOrCmd = e.ctrlKey || e.metaKey;
            if (isCtrlOrCmd && e.key === 'z' && !e.shiftKey) {
                e.preventDefault();
                this.undo();
            } else if (isCtrlOrCmd && e.key === 'z' && e.shiftKey) {
                e.preventDefault();
                this.redo();
            } else if (isCtrlOrCmd && e.key === 'y') {
                e.preventDefault();
                this.redo();
            }
        });
    }
}

// Initialize when DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    window.auroraApp = new AuroraApp();
});

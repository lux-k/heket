// Copyright (c) 2026 Kevin Lux
// SPDX-License-Identifier: AGPL-3.0-only

var detectionChanged = false;
var jedison = null;

async function update_ext_source () {
    const sourceId = this.value;

    if (!sourceId)
        return;
    
    if (sourceId === "0") {
        const selectElement = document.getElementById('audio_source_type');
        const allValues = Array.from(selectElement.options).map(opt => opt.value);
        allValues.forEach((div) => {
            clearDivFormElements("audio_source_" + div + "_div");
        });

        if (document.getElementById("ext_device").value === "")
            document.getElementById("ext_capture_button").textContent = "Capture";

    } else {
        const response = await fetch(`/api/source/${sourceId}`);
        const data = await response.json();
        console.log(data);
        var prefix = data.type + "_"
        document.getElementById("audio_source_type").value = data.type;
        switchAudioSourceType();

        for (const [key, value] of Object.entries(data)) {
            console.log(`Field: ${key} | Value: ${value}`);
            var elem = document.getElementById(prefix + key);
            console.log(prefix + key);
            if (elem != null) {
                elem.value = value ?? "";
                if (elem.type === 'checkbox' && value.length > 0)
                    elem.checked = true;
            }
        }

        if (document.getElementById("ext_device").value !== "")
            document.getElementById("ext_capture_button").textContent = "Captured ✓";
    }
}

if (document.getElementById("audio_source_id"))
    document.getElementById("audio_source_id").addEventListener("change", update_ext_source);

function clearDivFormElements(divId) {
  const container = document.getElementById(divId);
  if (!container) return;

  // 1. Clear all inputs (text, password, date, file, etc.)
  const inputs = container.querySelectorAll('input');
  inputs.forEach(input => {
    switch (input.type) {
      case 'checkbox':
      case 'radio':
        input.checked = false;
        break;
      default:
        input.value = '';
        break;
    }
  });

  // 2. Clear all textareas
  const textareas = container.querySelectorAll('textarea');
  textareas.forEach(textarea => textarea.value = '');

  // 3. Reset all dropdown selects
  const selects = container.querySelectorAll('select');
  selects.forEach(select => select.selectedIndex = 0); // Resets to the first option
}


function start_ext_capture() {
    const button = document.getElementById('ext_capture_button');
    const waiting = "Waiting for card..."
    if (!button)
        return;

    if (button.textContent !== waiting) {
        alert("Heket will automatically determine the relevant storage device for this source.\n\nLocate the device you wish to use. Click OK below and then plug it in to Heket within 30 seconds.");
        button.textContent = waiting;
        const res = fetch("/source_ext_capture");
    }
}

document.getElementById('record_form_save_button').addEventListener('click', async () => {
    jedison.showValidationErrors();

    const errors = jedison.getErrors(['error']);

    if (errors.length > 0) {
        console.log(errors);
        return;
    }

    const data = jedison.getValue();

    var record_type = document.getElementById('record_form_record_type').value;
    var record_type_id = document.getElementById('record_form_record_type_id').value;
    //var source_id = parseInt(document.getElementById('record_form_source_id').value);
    var rec_def_id = parseInt(document.getElementById('record_form_record_def_id').value);
    var record_id = parseInt(document.getElementById('record_form_record_id').value);


    var post = {};

    if (Number.isNaN(record_id)) {
        post = {"record_id": record_id, "record_type": record_type, "record_type_id": record_type_id, "record_definition_id": rec_def_id, "record": data,
            "observed": document.getElementById('record_observed_datetime').value, "timezone": Intl.DateTimeFormat().resolvedOptions().timeZone};
    } else {
        post = {"record_id": record_id, "record_definition_id": rec_def_id, "record": data,
            "observed": document.getElementById('record_observed_datetime').value, "timezone": Intl.DateTimeFormat().resolvedOptions().timeZone};
    }

    const res = await fetch('/api/record', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(post)
    });
    const dataRes = await res.json()

    postToast("Record updated");

    if (document.getElementById('source_info_dialog').open)
        await populateSourceDialog(dataRes["record_type_id"]);
    if (document.getElementById('heket_records_form'))
        await populateHeketFormDialog();
    document.getElementById('record_dialog').close();
});

async function newRecord(value,type,type_id="") {
    //value = record def id, type = type of record, e.g. source, heket, etc., type_id
    document.getElementById('record_form_record_def_id').value = value;
    document.getElementById('record_form_record_type').value = type;
    document.getElementById('record_form_record_type_id').value = type_id;
    document.getElementById('record_form_record_id').value = "";

    const res = await fetch("/api/record_definition/" + value);
    const data = await res.json();

    const { default: Jedison } = await import('/web_assets/ext/jedison/jedison.js');

    if (window.jedison)
        window.jedison.destroy();

    const container = document.querySelector('#record_form');
    container.replaceChildren();

    jedison = new Jedison.Create({
        container: document.querySelector('#record_form'),
        theme: new Jedison.Theme(),
        schema: data["definition"]
    });

    const now = new Date();
    now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    document.getElementById('record_observed_datetime').value = now.toISOString().slice(0, 16);

    document.getElementById("record_dialog").showModal();
}

async function showLabelTrainerDialog() {
    if (await label_trainer_next())
        document.getElementById("label_trainer_dialog").showModal();
    else
        alert("There aren't enough labeled recordings to practice yet.");
}

document.getElementById("label_trainer_mode").addEventListener("change", () => {
    var mode = document.getElementById('label_trainer_mode').value;

    document.getElementById('label_trainer_spectrogram_div').style.display = 'none';
    document.getElementById('label_trainer_audio_div').style.display = 'none';

    if (mode === "S") {
        document.getElementById('label_trainer_spectrogram_div').style.display = 'block';
    } else if (mode === "A") {
        document.getElementById('label_trainer_audio_div').style.display = 'block';
    } else {
        document.getElementById('label_trainer_spectrogram_div').style.display = 'block';
        document.getElementById('label_trainer_audio_div').style.display = 'block';
    }

    label_trainer_next();
});

document.getElementById("label_trainer_classes").addEventListener("change", () => {
    label_trainer_next();
});

var label_train_start = 0;
var label_train_end = 0;
var label_train_audio = document.getElementById('label_trainer_audio_audio');
var label_train_answer = "";

function label_train_end_fn() {
    if (label_train_audio.currentTime >= label_train_end) {
        label_train_audio.pause();
        label_train_audio.currentTime = label_train_start;
    }
}

function label_train_start_fn() {
    if (label_train_audio.currentTime < label_train_start ||
        label_train_audio.currentTime >= label_train_end) {
        label_train_audio.currentTime = label_train_start;
    }
}

label_train_audio.addEventListener("play", label_train_end_fn);
label_train_audio.addEventListener("timeupdate", label_train_start_fn);    

async function label_trainer_next() {
    
    const res = await fetch('/api/slice/random?classes=' + document.getElementById('label_trainer_classes').value);
    const data = await res.json();

    if (!data["detection_id"]) {
        return false;
    }

    var spectro = document.getElementById('label_trainer_spectrogram_img');
    spectro.src = `/spectrogram/${data['detection_id']}`;

    document.getElementById("label_trainer_feedback").innerHTML = "";
    document.getElementById("label_trainer_grade_button").textContent = "Check my answer";

    const start = data["slice_offset"] / data["duration"] * 100;
    const end = (data["slice_offset"] + data["slice_duration"]) / data["duration"] * 100;

    label_train_start = data["slice_offset"];
    label_train_end = data["slice_offset"] + data["slice_duration"];

    document.getElementById('label_trainer_spectrogram_overlay').style.background = `linear-gradient(
        to right,
        rgba(0,0,0,0.65) ${start}%,
        transparent ${start}%,
        transparent ${end}%,
        rgba(0,0,0,0.65) ${end}%
    )`;

    label_train_audio.src = `/recordings/${data['file']}`;
    label_train_answer = data["label"];

    var options = document.getElementById('label_trainer_options_div');
    options.innerHTML = "";
    data["options"].forEach(opt => {
        const label = document.createElement('label');
        const radio = document.createElement('input');
    
        radio.type = 'radio';
        radio.name = 'label-train-option';
        radio.value = opt;
        label.append(radio, ` ${opt}`);
        options.appendChild(label);
        options.appendChild(document.createElement("br"));
    });

    return true;
}

async function label_trainer_grade() {
    if (document.getElementById("label_trainer_grade_button").textContent.startsWith("Next")) {
        label_trainer_next();
    } else {
        const selected = document.querySelector('input[name="label-train-option"]:checked');
        if (selected) {
            if (selected.value !== label_train_answer) {
                selected.classList.remove("gentle_shake");
                void selected.offsetWidth;
                selected.classList.add("gentle_shake");
                document.getElementById("label_trainer_feedback").innerHTML = "Not quite. Try again!";
            } else {
                document.getElementById("label_trainer_feedback").innerHTML = "✅ Good work!";
                document.getElementById("label_trainer_grade_button").textContent = "Next recording";
            }
        }
    }
}

async function showSpeciesInfoDialog(class_id) {
    const res = await fetch('/api/enrichment/wikipedia/'+class_id);
    const data = await res.json();

    document.getElementById('species_info_title').innerHTML = data["title"];

    var html = "";
    if (data["iucn_redlist_label"])
        html += `<b>IUCN Red List status</b>: ${data['iucn_redlist_label']} (${data['iucn_redlist_abbr']})<br><br>`;

    if (data["img_file"])
        html += `<img src=\"/enrichment/wikipedia/${data['img_file']}\" style=\"float: left; max-width: 55%; height: auto; margin: 0 16px 12px 0;\">` ;

    if (data["extract"].startsWith("Information not found"))
        html += "No species information available for this class.";
    else {
        html += data["extract"] + `<br><br><smaller>Text from <a href=\"${data['url']}\">Wikipedia</a>, licensed under <a href=\"https://creativecommons.org/licenses/by-sa/4.0/\">CC BY-SA 4.0</a>.`
        if (data["iucn_redlist_label"])
            html += "<br>IUCN Red List status via Wikidata.";
    }

    if (data["img_file"])
        html += `<br>Photo: ${data['img_license']}`;

    html += "</smaller>";

    document.getElementById('species_info_writeup').innerHTML = html;
    document.getElementById("species_info_dialog").showModal();
}

async function showSourceDialog(sourceId) {
    await populateSourceDialog(sourceId);
    
    const container = document.querySelector('#record_form');
    container.replaceChildren();

    document.getElementById('record_form_source_id').value = sourceId;

    document.getElementById("source_info_dialog").showModal();
}

async function populateFormListBox(listbox, url) {
    const res = await fetch(url);
    const data = await res.json();

    s = document.getElementById(listbox)
    s.length = 0;

    const newOption = new Option("", "");
    s.add(newOption);

    for (const record of data.record_types) {
        const newOption = new Option(record.name, record.record_def_id);
        s.add(newOption);
    }

    return data;
}

async function populateFormRecords(div, url) {
    const res1 = await fetch(url);
    const data1 = await res1.json();

    const div1 = document.getElementById(div);
    var h = "";
    data1.forEach( entry => {
        h += `<div><abbr title="Edit"><a href="#" onclick="return editRecord(this,${entry.record_id})">✎</a></abbr> <abbr title="Delete"><a href="#" onclick="return deleteRecord(this,${entry.record_id})">🗑</a></abbr> ${entry.name}: ${entry.created_datetime}<br>${entry.line}<br></div>`;
    });

    div1.innerHTML = h;
}

async function populateHeketFormDialog() {
    await populateFormListBox("heket_new_record_select", "/api/heket");
    await populateFormRecords("heket_records_form", "/api/records?record_type=heket&record_type_id=1");
 }

 async function populateSiteFormDialog(siteId) {
    await populateFormListBox("site_new_record_select", "/api/sites");
    await populateFormRecords("site_records_form", "/api/records?record_type=site&record_type_id=" + siteId);
 }

async function populateSourceDialog(sourceId) {
    const data = await populateFormListBox("source_info_new_record_select", "/api/sources/" + sourceId);

    document.getElementById("source_info_name").innerHTML = data["name"]
    document.getElementById("source_info_type").innerHTML = data["type"]

    await populateFormRecords("source_info_records_form", "/api/records?record_type=source&record_type_id=" + sourceId);
 }

async function toggleRecordDefinition(id, status) {
    await fetch('/api/record_definition/' + id, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({"active": status=== "on" ? 1 : 0})
    });
}

async function deleteRecord(t, recordId) {
    if (confirm('Delete this record?')) {
        await fetch('/api/record/' + recordId, {
            method: 'DELETE',
        });
        t.parentElement.parentElement.remove();
    }

    postToast("Record deleted");
    return false;
}

async function editRecord(t, recordId) {
    document.getElementById('record_form_record_id').value = recordId;
    const res = await fetch("/api/record/" + recordId);
    const data = await res.json();

    const { default: Jedison } = await import('/web_assets/ext/jedison/jedison.js');

    if (window.jedison)
        window.jedison.destroy();

    const container = document.querySelector('#record_form');
    container.replaceChildren();

    jedison = new Jedison.Create({
        container: document.querySelector('#record_form'),
        theme: new Jedison.Theme(),
        schema: data["record"]["definition"],
        data: data["data"]
    });

    document.getElementById("record_observed_datetime").value = data["observed"];
    document.getElementById("record_dialog").showModal();
    return false;
}


async function exportDarwin() {
    const detectionId = document.getElementById("share_detection_id").value;
    const common_name = document.getElementById("dwc_common_name").value;
    const scientific_name = document.getElementById("dwc_scientific_name").value;

    const response = await fetch('/api/detections/export', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({"meta_data":{"license": document.getElementById("dwc_license").value, "location": document.getElementById("dwc_location_disclosure").value,
            "creator": document.getElementById("dwc_creator").value, "contact": document.getElementById("dwc_contact").value, "orcid": document.getElementById("dwc_orcid").value},

            "detections": [ {"detectionId": detectionId, "common_name": document.getElementById("dwc_common_name").value, 
                "scientific_name": document.getElementById("dwc_scientific_name").value, "remarks": document.getElementById("dwc_remarks").value,
            "verification": document.getElementById("dwc_verification").value}]})
    });

    if (!response.ok) {
        // Handle export failure
        return;
    }

    const blob = await response.blob();
    const url = URL.createObjectURL(blob);

    const a = document.createElement('a');
    a.href = url;
    a.download = 'heket-observation.zip';
    a.click();

    URL.revokeObjectURL(url);    
}

async function showShareDialog(detectionId) {
    await populateShareDialog(detectionId);
    document.getElementById("share_detection_dialog").showModal();
}

async function showDarwinExport(detectionId) {
    document.getElementById('dwc_scientific_name').value = document.getElementById('share_species').innerHTML;
    document.getElementById('dwc_common_name').value = document.getElementById('share_common_name').innerHTML;

    document.getElementById("darwin_export_dialog").showModal();
}

async function populateShareDialog(detectionId) {
    const res = await fetch("/api/detection/" + detectionId);
    const data = await res.json();


    const container_r = document.getElementById("share_detection_recips");
    container_r.innerHTML = "";

    data.shareable.forEach(entry => {
        container_r.innerHTML += `<input id="shareRecip-${entry.value}" class="${entry.class ?? ""}" name="shareRecip" type="checkbox" value="${entry.value}">${entry.name}<br><small>&#9432; ${entry.warning}</small><br><br>`;
     });

    document.getElementById("share_detection_id").value = detectionId;

    const container = document.getElementById("share_detection_text");
    container.innerHTML = "";
   
    const div = document.createElement("div");

    div.className = "entry";
    div.innerHTML = `Label: `;
    var h = "";
    h += "<select id=\"share_label_select\">";
    data.labels.forEach( entry => {
        h += `<option value="${(entry.species + '|' + entry.common_name )?? "?"}">${entry.label}</option>`;
    });
    h += "</select><br>";

    div.innerHTML += h;
    
    div.innerHTML += `Species: <span id="share_species" style="display: inline"></span><br>Common Name: <span id="share_common_name" style="display: inline"></span><br>Captured: ${data.ts_formatted}<br><br><img src="/spectrogram/${data.detectionId}"><br><br><audio controls src=\"recordings/${data.file}\"></audio><br>`;
    
    container.appendChild(div);
    
    var f = function() {
        var val = document.getElementById('share_label_select').value;
        
        if (val === "?")
            document.querySelectorAll('.share-requires-species').forEach(
                entry => {entry.checked = false; entry.disabled = true;}
            ); 
        else {
            document.querySelectorAll('.share-requires-species').forEach(
                entry => {entry.disabled = false;}
            ); 
        }

        var arr = document.getElementById('share_label_select').value.split("|");
        document.getElementById('share_species').innerHTML = arr[0] ?? "?";
        document.getElementById('share_common_name').innerHTML = arr[1] ?? "?";
    };

    if (data.shared.length > 0) {
        data.shared.forEach(entry => {
            if (entry.url)
                container_r.innerHTML += `<a href="${entry.url}">${entry.name} (click to see)<br>`;
            else
                container_r.innerHTML += `${entry.name} (already shared)<br>`;
        });
    }

    if (container_r.innerHTML == "") 
        container_r.innerHTML = "No recipients available.";

    document.getElementById('share_label_select').addEventListener("change", f);
    f();

}

 async function shareDetection() {
     const checkedBoxes = document.querySelectorAll('input[name="shareRecip"]:checked');
    
    // Extract the values into a clean array
    const selectedValues = Array.from(checkedBoxes).map(cb => cb.value);
    const detectionId = document.getElementById("share_detection_id").value;
    const labelSelect = document.getElementById("share_label_select");
    const label = labelSelect.options[labelSelect.selectedIndex].text;

    await fetch('/api/detection/' + detectionId + '/share', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ recipients: selectedValues, label: label})
    });

    document.getElementById("share_detection_dialog").close();
}

function labelClip(file, label) {
    fetch('/label', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file, label })
    }).then(() => {
        location.reload(); // or remove row dynamically
    });
}

const preview = document.getElementById("spectrogram-preview");
const image = document.getElementById("spectrogram-image");
const labels = document.getElementById("spectrogram-labels");
const weather = document.getElementById("weather");
const last_heard = document.getElementById("last-heard");
const playhead = document.getElementById("spectrogram-playhead");
var activeaudio = null;
var pinnedspectro = false;

document.getElementById('frog-calling-button').addEventListener("click", async function () {
    const res = await fetch("/review_add", {
        method: "GET"
    });
})

document.getElementById('slice-save-label-button').addEventListener("click", async function () {

    const activeSlice = document.querySelector(".spectrogram-slice.active");

    if (!activeSlice) {
        return;
    }

    const sliceId = activeSlice.dataset.sliceId;
    const detectionId = activeSlice.dataset.detectionId;
    
    const newLabel = document.getElementById("slice-label").value;
    activeSlice.textContent = newLabel + "\n✅";
    
    const data = new FormData();
    data.append("label", newLabel);

    const res = await fetch("/api/detections/" + detectionId + "/slice/"+ sliceId, {
        method: "PATCH",
        body: data
    });
    detectionChanged = true;
});

async function save_slice_curation() {
    const activeSlice = document.querySelector(".spectrogram-slice.active");

    if (!activeSlice) {
        return;
    }

    const sliceId = activeSlice.dataset.sliceId;
    const detectionId = activeSlice.dataset.detectionId;

    const newCuration = document.getElementById("slice-curation").value;
    console.log(sliceId, newCuration);
    
    const data = new FormData();
    data.append("curation", newCuration);

    const res = await fetch("/api/detections/" + detectionId + "/slice/"+ sliceId, {
        method: "PATCH",
        body: data
    });
    detectionChanged = true;    
}

var end = 0;

document.getElementById('slice-replay-button').addEventListener("click", async function () {
    const activeSlice = document.querySelector(".spectrogram-slice.active");

    if (!activeSlice) {
        return;
    }

    const isPlaying = activeaudio && !activeaudio.paused && !activeaudio.ended && activeaudio.readyState > 2;
    if (isPlaying) {
        //this.textContent = "▶";
        end = 0;
        stopAtEnd();
    } else {
//        this.textContent = "◼";
        playSlice(parseFloat(activeSlice.dataset.audioOffset), parseFloat(activeSlice.dataset.audioDuration));
    }
});

function playSlice(offset, duration) {
    end = offset + duration;

    activeaudio.currentTime = offset;
    activeaudio.play();

    activeaudio.addEventListener("timeupdate", stopAtEnd);
}

function stopAtEnd() {
    if (activeaudio.currentTime >= end || end == 0) {
        activeaudio.pause();
        activeaudio.removeEventListener("timeupdate", stopAtEnd);
//        document.getElementById('slice-replay-button').textContent = "▶";
    }
}

document
.querySelectorAll(".detection-item")
.forEach(row => {
    row.addEventListener("mouseenter", async e => {
        const eventId = row.dataset.eventId;
        image.src = "/spectrogram/" + eventId;
        preview.style.display = "block";
        preview.style.left = (e.pageX + 20) + "px";
        preview.style.top = (e.pageY + 30) + "px";
        if (activeaudio != null) {
            activeaudio.removeEventListener("timeupdate",updatePlayhead)
            activeaudio.removeEventListener("timeupdate", stopAtEnd);
        }

        activeaudio = row.parentElement.querySelector("audio");
        activeaudio.addEventListener("timeupdate", updatePlayhead);
  
        const res = await fetch("/api/detections/" + eventId + "/slices");
        const slices = await res.json();

        const detectionDuration = slices.duration;

        labels.innerHTML = "";
        const form = document.getElementById("spectrogram-label-update");
        form.style.display = "none";

        for (const slice of slices.slices) {
            const box = document.createElement("div");
            var current_label = ""
            box.className = "spectrogram-slice";
            if (slice.labeled != null) {
                box.textContent = slice.labeled + "\n✅";
                current_label = slice.labeled
            } else {
                box.textContent = slice.prediction + "\n(" + slice.confidence.toFixed(2) + ")";
                current_label = slice.prediction
            }

            box.dataset.sliceId = slice.slice_id;
            box.dataset.detectionId = eventId
            box.dataset.audioOffset = slice.offset;
            box.dataset.audioDuration = slice.duration;

            box.style.left =
                `${(slice.offset / detectionDuration) * 100}%`;

            box.style.width =
                `${(slice.duration / detectionDuration) * 100}%`;

            box.addEventListener("click", function () {

                document.querySelectorAll(".spectrogram-slice").forEach(slice => {
                    slice.classList.remove("active");
                });

                this.classList.add("active");

                const form = document.getElementById("spectrogram-label-update");
                document.getElementById("slice-label").value = current_label;
                document.getElementById("slice-curation").value = slice.curation ?? "";
                document.getElementById("slice-model-prediction").textContent = slice.prediction + " ("  + slice.confidence.toFixed(2) + ")";
                form.style.display = "block";
            });

            labels.appendChild(box);
        }
    });

    row.addEventListener("mouseleave", () => {
        if (!pinnedspectro)
            preview.style.display = "none";
        if (detectionChanged) 
            location.reload();
    });

    row.addEventListener("click", () => {
        pinnedspectro = !pinnedspectro
    });
});


function updatePlayhead() {
    if (!activeaudio.duration)
        return;

    const x =
        (activeaudio.currentTime / activeaudio.duration) *
        image.clientWidth;

    playhead.style.left = `${x}px`;
}

document
.querySelectorAll(".weather-item")
.forEach(row => {
    row.addEventListener("mouseenter", e => {
        const eventId = row.dataset.eventId;
        weather.innerHTML = eventId
        weather.style.display = "block";
        weather.style.left = (e.pageX + 20) + "px";
        weather.style.top = (e.pageY + 30) + "px";
    });

    row.addEventListener("mouseleave", () => {
        weather.style.display = "none";
    });
});

document.querySelectorAll('fieldset legend').forEach(legend => {
  legend.addEventListener('click', () => {
    // Find the closest parent fieldset and toggle the class
    legend.closest('fieldset').classList.toggle('collapsed');
  });
});

const last_heard_things = [];
last_heard_update = 0;

async function updateSoundscapeHTML(data) {
    const max_msg = 10;
    try {
        if (data["last_update"] > last_heard_update) {
            const msg = data["label"] + " " + data["confidence"];
            last_heard.innerHTML = "&#x1F442 " + msg;
            last_heard_things.push(msg);
            if (last_heard_things.length > max_msg)
                last_heard_things.shift();
            
            last_heard.title = last_heard_things.toReversed().join("\\n");
            last_heard_update = data["last_update"];
        }
    } catch (err) {
        console.log(err);
    }
}

const toast = document.getElementById("toast");

var toastTimeout = setTimeout(() => {{
    if (toast) toast.style.display = "none";
    toastTimeout = null;
}}, 5000);

const evt = new EventSource('/event_stream');
evt.addEventListener('soundscape', (event) => {
    try {
        var data = JSON.parse(event.data);
        updateSoundscapeHTML(data);
    } catch (err) {
        console.log(err);
    }
});

evt.addEventListener('ext_device_found', (event) => {
    try {
        var data = JSON.parse(event.data);
        const d = document.getElementById('ext_device')
        if (d) {
            d.value = data.device;
            document.getElementById('ext_capture_button').textContent = "Captured ✓";
        }
    } catch (err) {
        console.log(err);
    }
});

evt.addEventListener('ext_device_not_found', (event) => {
    try {
        const d = document.getElementById('ext_capture_button')
        if (d) {
            d.textContent = "Capture";
        }
    } catch (err) {
        console.log(err);
    }
});

function postToast(message) {
    toast.style.display = "block";

    if (toastTimeout) {
        // it's already displayed... extend and add
        clearTimeout(toastTimeout)
        toast.innerHTML += message + "<br>";            
    } else {
        toast.innerHTML = message + "<br>";
    }

    toastTimeout = setTimeout(() => {{
        if (toast) toast.style.display = "none";
        toastTimeout = null;
    }}, 5000);
}

evt.addEventListener('notification', (event) => {
    try {
        var data = JSON.parse(event.data);
        postToast(data.message);

    } catch (err) {
        console.log(err);
    }
});

evt.addEventListener('source_state', (event) => {
    try {
        var data = JSON.parse(event.data);
        const el = document.getElementById(`source-status-${data["source_id"]}`);
        if (!el) return;

        console.log("found el");

        if (!['ready', 'busy', 'unknown'].includes(data["status"])) {
            state = 'unknown';
        }

        el.classList.remove('ready', 'busy', 'unknown');
        el.classList.add(data["status"]);
    } catch (err) {
        console.log(err);
    }
});

// to make sure the browser releases the SSE connection
window.addEventListener("pagehide", () => {
    evt.close();
});

function showSetupTab(name) {
    document.querySelectorAll('.setup-pane').forEach(pane => {
        pane.hidden = pane.id !== `tab-${name}`;
    });

    document.querySelectorAll('.setup-tabs button').forEach(button => {
        button.classList.toggle('active', button.id === `btn-${name}`);
    });
    
    sessionStorage.setItem('heket-setup-tab', name);
}


if (document.getElementById("heket_records_form"))
    populateHeketFormDialog();

//if (document.getElementById("site_records_form"))
//    populateSiteFormDialog();
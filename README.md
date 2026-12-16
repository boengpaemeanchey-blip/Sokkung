# ONC Caption Studio

**ជំនាន់ទី1.0.4 by Sokkong-សុខគង់**

កម្មវិធីកាត់តវីដេអូ និងសរសេរ Caption លើវីដេអូម្ដងបានច្រើនវីដេអូ (Batch Video Editor & Captioner) សម្រាប់ Windows។

## របៀបបើកប្រើប្រាស់ (How to Run)
- ចុចពីរដងលើ `Launch_ONC_Caption_Studio.bat`
- ឬបើកតាម Terminal:
  ```powershell
  .\.venv\Scripts\python.exe main.py
  ```

## មុខងារសំខាន់ៗ (Features)
- **Batch Queue**: បន្ថែមវីដេអូច្រើន ឬ Folder ទាំងមូល (អូសទម្លាក់ក៏បាន)។
- **Caption Modes**:
  - **Caption រួម**: សរសេរម្ដង អនុវត្តលើគ្រប់វីដេអូទាំងអស់។
  - **Caption តាមវីដេអូនីមួយៗ**: កែតាមវីដេអូនីមួយៗ, **បិទភ្ជាប់ Caption ច្រើន (1 ជួរ = 1 វីដេអូ)**, យកឈ្មោះ File ធ្វើជា Caption, ឬនាំចូល `.srt`។
  - **Timed Segments**: បន្ថែមឃ្លា Caption ច្រើនតាមម៉ោង (Start/End)។
- **Khmer Unicode Support**: គាំទ្រ Font ខ្មែរទាំងអស់ក្នុង Windows (HarfBuzz shaping ត្រឹមត្រូវ មិនបែកស្រៈ មិនបាត់ជើង) + អូសទីតាំង Caption ផ្ទាល់លើ Preview។
- **កាត់តវីដេអូ (Cut & Video)**: កាត់ក្បាល/កន្ទុយ (Trim Start/End), ប្ដូរទំហំ (9:16, 16:9, 1:1, 4:5, Original) ជាមួយ Blur/Solid/Crop, ល្បឿន, សំឡេង, Watermark Logo, និងភ្លេងខាងក្រោយ (BGM)។
- **Fast Batch Export**: រកឃើញ GPU Encoder (NVENC / QSV / AMF) ដោយស្វ័យប្រវត្តិ ឬប្រើ CPU (`libx264`)។

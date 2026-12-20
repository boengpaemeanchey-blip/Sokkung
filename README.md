# ONC Caption Studio

**ជំនាន់ទី1.0.10 by Sokkong-សុខគង់**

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
- **Caption ពីសំឡេង (AI)**: ចុច `🎤 បង្កើត Caption ពីសំឡេង (AI)` ដើម្បីស្ដាប់សំឡេងនិយាយខ្មែរ ហើយបង្កើត Timed Captions ដោយស្វ័យប្រវត្តិ (Model `Thareah/Tha-ASR` ដំណើរការក្នុង AI Engine ដូចគ្នានឹង VoxCPM2)។
- **ផ្ទាំងអក្សរ Hook**: បន្ថែម កែ ឬលុប Hook (ប្រអប់អក្សរធំៗខាងលើវីដេអូ) ដែលបង្ហាញលើគ្រប់វីដេអូ ជាមួយម៉ូដពណ៌ ទំហំ ទីតាំង និងម៉ោងចាប់ផ្ដើម/បញ្ចប់។
- **Safe Zone**: បង្ហាញតំបន់សុវត្ថិភាពរបស់ TikTok, Reels, Shorts ឬគ្រប់ Platform លើ Preview ប្រអប់ដែលនៅក្រៅនឹងមានពណ៌ក្រហម ហើយប៊ូតុង `📐 ដាក់ក្នុង Safe Zone` រំកិលវាចូលវិញ។
- **ចលនាអក្សរ (Text Animation)**: Pop, Fade, Slide Up, Typewriter, Word Pop និង Karaoke (បន្លិចពាក្យ) ដែលមិនបំបែកស្រៈ ឬជើងខ្មែរ មើលឃើញលើ Preview ដូច Export ហើយមានម៉ូដ 🔥 ពេញនិយមថ្មី ៤។
- **ម៉ូត Subtitle (Subtitle Styles)**: Gallery រូបតូចៗ ចុចម្ដងប្ដូររូបរាង Caption ភ្លាម (Black Bar, White Bar, Border, Highlight, Block, Translucent, Gradient, Neon Glow ...) មានជួររូបម៉ូតនៅក្រោម Preview និងរបារ `🎨 កែលឿន` (ពុម្ពអក្សរ ពណ៌/Gradient ស៊ុម/ពន្លឺ/ស្រមោល តម្រឹម និងបន្លិចពាក្យសំខាន់)។
- **Fast Batch Export**: រកឃើញ GPU Encoder (NVENC / QSV / AMF) ដោយស្វ័យប្រវត្តិ ឬប្រើ CPU (`libx264`)។

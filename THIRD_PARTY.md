# Лицензия и происхождение кода

Liquid Slicer распространяется под GNU Affero General Public License, version 3. Полный текст находится в LICENSE. Исходники, Cargo.lock и сценарии установки находятся в этом проекте.

* Для объединения контуров сечения и смещения границ используется iOverlay и библиотеки семейства iShape-Rust. Версии зафиксированы в Cargo.lock. [iOverlay и условия лицензии](https://github.com/iShape-Rust/iOverlay)
* Ручное рассечение адаптирует из OrcaSlicer и PrusaSlicer размещение соединителей в координатах плоскости, встроенный шип и отдельный двусторонний штифт. Авторы OrcaSlicer, Bambu Studio и PrusaSlicer, GNU AGPLv3. Интерфейс WebKit и построение тел через Manifold (Apache-2.0) реализованы для Liquid Slicer. [GLGizmoCut.cpp, версия исходника](https://github.com/OrcaSlicer/OrcaSlicer/blob/9cdaaedad786974743122961e53aaa1301aa47ef/src/slic3r/GUI/Gizmos/GLGizmoCut.cpp) · [Manifold](https://github.com/elalish/manifold)
* Экспорт диапазона в GIF, автономный HTML и воксельный STL реализован для Liquid Slicer по мотивам трёх команд UVtools. [GIF](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/Operations/OperationLayerExportGif.cs) · [HTML](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/Operations/OperationLayerExportHtml.cs) · [Mesh](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/Operations/OperationLayerExportMesh.cs)
* Команды изменения положения и масштаба выделения реализованы по описанию инструментов PrusaSlicer. Параметр печатной гаммы соответствует диапазону и режиму бинаризации PrusaSlicer. Фильтр XY работает с интервалами собственного растеризатора Liquid Slicer. [PrusaSlicer, инструменты преобразования](https://help.prusa3d.com/article/move-rotate-scale-tools_1914) · [PrintConfig.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.4/src/libslic3r/PrintConfig.cpp) · [AGGRaster.hpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.4/src/libslic3r/SLA/AGGRaster.hpp)
* Послойное определение присосок в `src/native/cups.rs` адаптировано по алгоритму Encrust (Encrust contributors, AGPL-3.0-only). Liquid Slicer отслеживает начало замыкания, первое открытие пути наружу, перекрытие полости и слияния при пороге засветки 50 %. Отбор по площади в пикселях выбран для предпросмотра Liquid Slicer. [Исходный алгоритм Encrust](https://github.com/vvvlladimir/Encrust/blob/3a2119258db224a1867cf1c9dca08afbf0e41ed4/crates/core-analysis/src/cups.rs)
* Команды экспорта диапазона слоёв, проекции и тепловой карты написаны для Liquid Slicer по мотивам инструментов экспорта UVtools. Тепловая карта Liquid Slicer считает слои с ненулевой засветкой в каждой точке. [UVtools, экспорт слоёв](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/Operations/OperationLayerExportImage.cs) · [UVtools, Heat Map](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/Operations/OperationLayerExportHeatMap.cs)
* Диагностика частичного перекрытия, поиск скачка площади и статистика смолы реализованы по мотивам анализа слоёв UVtools и статистики SLA в PrusaSlicer. [UVtools, IssueManager](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/Managers/IssueManager.cs) · [PrusaSlicer, расчёт статистики SLA](https://github.com/prusa3d/PrusaSlicer/blob/master/src/libslic3r/src/libslic3r/SLAPrintSteps.cpp)
* Импорт геометрии 3MF, добавление фигур и команды работы с объектами написаны для Liquid Slicer. [PrusaSlicer, галерея фигур](https://help.prusa3d.com/article/shape-gallery_301453) · [PrusaSlicer, формат проектов 3MF](https://help.prusa3d.com/article/saving-projects-as-3mf_1773)
* Для анализа слоёв использованы определения площади ненулевых пикселей и габаритов из UVtools. Пипетка, пороговый просмотр и навигация по статистике реализованы в интерфейсе Liquid Slicer. [UVtools Layer.cs](https://github.com/sn4k3/UVtools/blob/master/UVtools.Core/Layers/Layer.cs) · [UVtools LayerPreview](https://github.com/sn4k3/UVtools/blob/master/UVtools.UI/MainWindow.LayerPreview.cs) · [UVtools OperationThreshold](https://github.com/sn4k3/UVtools/blob/master/UVtools.Core/Operations/OperationThreshold.cs)
* Разделение оболочек, задание числа экземпляров и экспорт выделения реализованы по описанию команд PrusaSlicer. [Split to objects](https://help.prusa3d.com/article/split-to-objects-parts_1751) · [Copy, paste, instances](https://help.prusa3d.com/article/copy-paste-instances_1769) · [Export](https://help.prusa3d.com/article/export_1771)
* Расчёт зависимости шага внутренних точек опоры от плотности в `src/native/mesh.rs` адаптирован на Rust 15 ноября 2026 года из SampleConfigFactory::apply_density. Авторы исходной реализации — Prusa Research и участники PrusaSlicer. Алгоритм выбора контактных граней, вертикальные стойки и растеризатор Liquid Slicer реализованы отдельно. [PrusaSlicer 2.9.7, SampleConfigFactory.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/SLA/SupportIslands/SampleConfigFactory.cpp)
* Ветвящиеся опоры в `src/native/mesh.rs` адаптированы на Rust 16 ноября 2026 года из `BranchingTree` PrusaSlicer 2.9.7: построение дерева, поиск точки слияния конусов `find_merge_pt` и ограничение длины ветви. Copyright (c) Prusa Research 2020–2023 Tomáš Mészáros, Lukáš Hejl и участники PrusaSlicer, AGPL-3.0. Проверка балки на пересечение с моделью, геометрия стоек и оснований реализованы в Liquid Slicer отдельно. [BranchingTree.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/BranchingTree/BranchingTree.cpp) · [PointCloud.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/BranchingTree/PointCloud.cpp) · [SupportTreeUtils.hpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/SLA/SupportTreeUtils.hpp)
* В Liquid Slicer каждая ветвь строится полным круглым сечением, после чего объёмы ветвей объединяет Rust-библиотека boolmesh (MPL-2.0, Saki Komikado). Для сравнения использовалась реализация цилиндрических и конических ветвей SLA в PrusaSlicer. [boolmesh 0.2.2, исходники](https://docs.rs/crate/boolmesh/0.2.2/source/) · [PrusaSlicer, SupportTreeMesher.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/SLA/SupportTreeMesher.cpp)
* Полость в `src/native/volume.rs` повторяет параметры и поведение hollowing PrusaSlicer 2.9.7 (`hollowing_min_thickness`, `hollowing_quality`); геометрия разреженного SDF и marching tetrahedra написана отдельно. Архитектура узкополосного SDF и извлечения поверхности изучена по документации Encrust (`core-volume`, AGPL-3.0-only), исходный код не копировался. [PrusaSlicer Hollowing.hpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/SLA/Hollowing.hpp) · [Encrust hollowing.md](https://github.com/vvvlladimir/Encrust/blob/main/docs/design/hollowing.md)
* Последовательность запросов SDCP v1 для прямой передачи GOO реализована по описанию протокола Cassini. Кодирование MQTT 3.1.1 выполняет mqttbytes (Apache-2.0), раздачу файла по HTTP — tiny_http (MIT или Apache-2.0). [Описание обмена Cassini](https://github.com/vvuk/cassini#protocol-description)
* Проверка версии хоста OctoPrint, загрузка multipart в каталог назначения и выбор съёмного носителя в `desktop/print_transfer.py` адаптированы из PrusaSlicer 2.9.4. Copyright (c) Prusa Research 2018–2023 и Martin Loidl 2018, AGPL-3.0-or-later. Фильтрация способов передачи по совместимости устройства следует модели RemotePrinter и MappedDevice из UVtools 7.1.2. [OctoPrint.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.4/src/slic3r/Utils/OctoPrint.cpp) · [RemovableDriveManager.cpp](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.4/src/slic3r/GUI/RemovableDriveManager.cpp) · [UVtools Network](https://github.com/sn4k3/UVtools/tree/v7.1.2/UVtools.Core/Network)
* Структуры и порядок полей CTB Encrypted v4, обработка серий и маскирование данных в `src/native/ctb.rs` адаптированы на Rust 15 ноября 2026 года по реализации UVtools 7.1.2. Copyright 2020–2026 © PTRTECH, Tiago Conceição (sn4k3) и участники UVtools, AGPL-3.0. Уведомление формата CBD Technology сохранено в CTB. [UVtools 7.1.2](https://github.com/sn4k3/UVtools/tree/v7.1.2/UVtools.Core/FileFormats)
* Структуры заголовка, миниатюр и послойных параметров классических CTB v3 и v4, включая вариант UniFormation GKtwo, в `src/native/ctb_classic.rs` адаптированы на Rust по ChituboxFile из UVtools 7.1.2. Copyright 2020–2026 © PTRTECH, Tiago Conceição (sn4k3) и участники UVtools, AGPL-3.0. [Исходный файл UVtools](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/FileFormats/ChituboxFile.cs)
* Поиск площадок в `src/native/place_faces.rs` адаптирован на Rust из `GLGizmoFlatten::update_planes` PrusaSlicer 2.9.4. Copyright (c) Prusa Research 2019–2023, Oleksandra Iushchenko, Lukáš Matěna, Enrico Turri, Filip Sykala и Vojtěch Bubník, AGPL-3.0-or-later. Выпуклую оболочку строит Parry (Apache-2.0). Выбор положения по высоте среди найденных площадок реализован в Liquid Slicer. [Исходный файл PrusaSlicer](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.4/src/slic3r/GUI/Gizmos/GLGizmoFlatten.cpp)
* Заголовок, таблица слоёв и кодирование масок FDG v2 в `src/native/fdg.rs` адаптированы на Rust по FDGFile из UVtools 7.1.2. Copyright 2020–2026 © PTRTECH, Tiago Conceição (sn4k3) и участники UVtools, AGPL-3.0. [Исходный файл UVtools](https://github.com/sn4k3/UVtools/blob/v7.1.2/UVtools.Core/FileFormats/FDGFile.cs)
* Потоковая запись и чтение GOO V3.0 в `src/native/goo.rs` используют [спецификацию ELEGOO](https://github.com/elegooofficial/GOO) и Rust-библиотеку [goo 0.1.1](https://crates.io/crates/goo/0.1.1) для заголовка, миниатюр и кодирования серий пикселей.
* Геометрия экранов и параметры отрыва в `desktop/printers.json` перенесены из профилей PrusaSlicer в UVtools 7.1.2 (PTRTECH и участники, AGPL-3.0). В парах параметров движения и пауз первое значение относится к нижним слоям, второе к обычным. [Исходные профили](https://github.com/sn4k3/UVtools/tree/v7.1.2/PrusaSlicer/printer)
* Подложка под опорами в `src/native/mesh.rs` использует параметры режимов **Cross Grid** и **Hexagonal Grid** из CHITUBOX для толщины, отступа, размера ячейки, ширины стенки и скоса. В Liquid Slicer у сот внешний край следует по граням крайних ячеек. Верхняя кромка подложки нависает над столом. Реализация написана отдельно по опубликованной документации CHITUBOX; исходный код приложения не использован. [CHITUBOX Raft Settings](https://docs.chitubox.com/en-US/chitubox-pro/latest/support/support-configuration)
* Для 3DM используются [rhino3dm и openNURBS](https://github.com/mcneel/rhino3dm). Для IGES и триангуляции CAD-поверхностей используются [OCP](https://github.com/CadQuery/OCP) и [Open CASCADE](https://dev.opencascade.org/). Для STEP используются Cascadio и Open CASCADE. Rust-библиотеки, библиотеки Python и системные GTK/WebKit сохраняют собственные лицензии.

## iOverlay, iFloat, iShape, iTree, iKeySort

MIT License

Copyright (c) 2023 iShape-Rust (iOverlay, iFloat, iShape)

Copyright (c) 2024 iShape-Rust (iTree, iKeySort)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## goo 0.1.1

MIT License

Copyright (c) 2024 Connor Slade

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Chrono

Rust-chrono is dual-licensed under The MIT License [1] and
Apache 2.0 License [2]. Copyright (c) 2014--2026, Kang Seonghoon and
contributors.

Nota Bene: This is same as the Rust Project's own license.


[1]: <http://opensource.org/licenses/MIT>, which is reproduced below:

~~~~
The MIT License (MIT)

Copyright (c) 2014, Kang Seonghoon.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
~~~~


[2]: <http://www.apache.org/licenses/LICENSE-2.0>, which is reproduced below:

~~~~
                              Apache License
                        Version 2.0, January 2004
                     http://www.apache.org/licenses/

TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

1. Definitions.

   "License" shall mean the terms and conditions for use, reproduction,
   and distribution as defined by Sections 1 through 9 of this document.

   "Licensor" shall mean the copyright owner or entity authorized by
   the copyright owner that is granting the License.

   "Legal Entity" shall mean the union of the acting entity and all
   other entities that control, are controlled by, or are under common
   control with that entity. For the purposes of this definition,
   "control" means (i) the power, direct or indirect, to cause the
   direction or management of such entity, whether by contract or
   otherwise, or (ii) ownership of fifty percent (50%) or more of the
   outstanding shares, or (iii) beneficial ownership of such entity.

   "You" (or "Your") shall mean an individual or Legal Entity
   exercising permissions granted by this License.

   "Source" form shall mean the preferred form for making modifications,
   including but not limited to software source code, documentation
   source, and configuration files.

   "Object" form shall mean any form resulting from mechanical
   transformation or translation of a Source form, including but
   not limited to compiled object code, generated documentation,
   and conversions to other media types.

   "Work" shall mean the work of authorship, whether in Source or
   Object form, made available under the License, as indicated by a
   copyright notice that is included in or attached to the work
   (an example is provided in the Appendix below).

   "Derivative Works" shall mean any work, whether in Source or Object
   form, that is based on (or derived from) the Work and for which the
   editorial revisions, annotations, elaborations, or other modifications
   represent, as a whole, an original work of authorship. For the purposes
   of this License, Derivative Works shall not include works that remain
   separable from, or merely link (or bind by name) to the interfaces of,
   the Work and Derivative Works thereof.

   "Contribution" shall mean any work of authorship, including
   the original version of the Work and any modifications or additions
   to that Work or Derivative Works thereof, that is intentionally
   submitted to Licensor for inclusion in the Work by the copyright owner
   or by an individual or Legal Entity authorized to submit on behalf of
   the copyright owner. For the purposes of this definition, "submitted"
   means any form of electronic, verbal, or written communication sent
   to the Licensor or its representatives, including but not limited to
   communication on electronic mailing lists, source code control systems,
   and issue tracking systems that are managed by, or on behalf of, the
   Licensor for the purpose of discussing and improving the Work, but
   excluding communication that is conspicuously marked or otherwise
   designated in writing by the copyright owner as "Not a Contribution."

   "Contributor" shall mean Licensor and any individual or Legal Entity
   on behalf of whom a Contribution has been received by Licensor and
   subsequently incorporated within the Work.

2. Grant of Copyright License. Subject to the terms and conditions of
   this License, each Contributor hereby grants to You a perpetual,
   worldwide, non-exclusive, no-charge, royalty-free, irrevocable
   copyright license to reproduce, prepare Derivative Works of,
   publicly display, publicly perform, sublicense, and distribute the
   Work and such Derivative Works in Source or Object form.

3. Grant of Patent License. Subject to the terms and conditions of
   this License, each Contributor hereby grants to You a perpetual,
   worldwide, non-exclusive, no-charge, royalty-free, irrevocable
   (except as stated in this section) patent license to make, have made,
   use, offer to sell, sell, import, and otherwise transfer the Work,
   where such license applies only to those patent claims licensable
   by such Contributor that are necessarily infringed by their
   Contribution(s) alone or by combination of their Contribution(s)
   with the Work to which such Contribution(s) was submitted. If You
   institute patent litigation against any entity (including a
   cross-claim or counterclaim in a lawsuit) alleging that the Work
   or a Contribution incorporated within the Work constitutes direct
   or contributory patent infringement, then any patent licenses
   granted to You under this License for that Work shall terminate
   as of the date such litigation is filed.

4. Redistribution. You may reproduce and distribute copies of the
   Work or Derivative Works thereof in any medium, with or without
   modifications, and in Source or Object form, provided that You
   meet the following conditions:

   (a) You must give any other recipients of the Work or
       Derivative Works a copy of this License; and

   (b) You must cause any modified files to carry prominent notices
       stating that You changed the files; and

   (c) You must retain, in the Source form of any Derivative Works
       that You distribute, all copyright, patent, trademark, and
       attribution notices from the Source form of the Work,
       excluding those notices that do not pertain to any part of
       the Derivative Works; and

   (d) If the Work includes a "NOTICE" text file as part of its
       distribution, then any Derivative Works that You distribute must
       include a readable copy of the attribution notices contained
       within such NOTICE file, excluding those notices that do not
       pertain to any part of the Derivative Works, in at least one
       of the following places: within a NOTICE text file distributed
       as part of the Derivative Works; within the Source form or
       documentation, if provided along with the Derivative Works; or,
       within a display generated by the Derivative Works, if and
       wherever such third-party notices normally appear. The contents
       of the NOTICE file are for informational purposes only and
       do not modify the License. You may add Your own attribution
       notices within Derivative Works that You distribute, alongside
       or as an addendum to the NOTICE text from the Work, provided
       that such additional attribution notices cannot be construed
       as modifying the License.

   You may add Your own copyright statement to Your modifications and
   may provide additional or different license terms and conditions
   for use, reproduction, or distribution of Your modifications, or
   for any such Derivative Works as a whole, provided Your use,
   reproduction, and distribution of the Work otherwise complies with
   the conditions stated in this License.

5. Submission of Contributions. Unless You explicitly state otherwise,
   any Contribution intentionally submitted for inclusion in the Work
   by You to the Licensor shall be under the terms and conditions of
   this License, without any additional terms or conditions.
   Notwithstanding the above, nothing herein shall supersede or modify
   the terms of any separate license agreement you may have executed
   with Licensor regarding such Contributions.

6. Trademarks. This License does not grant permission to use the trade
   names, trademarks, service marks, or product names of the Licensor,
   except as required for reasonable and customary use in describing the
   origin of the Work and reproducing the content of the NOTICE file.

7. Disclaimer of Warranty. Unless required by applicable law or
   agreed to in writing, Licensor provides the Work (and each
   Contributor provides its Contributions) on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
   implied, including, without limitation, any warranties or conditions
   of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
   PARTICULAR PURPOSE. You are solely responsible for determining the
   appropriateness of using or redistributing the Work and assume any
   risks associated with Your exercise of permissions under this License.

8. Limitation of Liability. In no event and under no legal theory,
   whether in tort (including negligence), contract, or otherwise,
   unless required by applicable law (such as deliberate and grossly
   negligent acts) or agreed to in writing, shall any Contributor be
   liable to You for damages, including any direct, indirect, special,
   incidental, or consequential damages of any character arising as a
   result of this License or out of the use or inability to use the
   Work (including but not limited to damages for loss of goodwill,
   work stoppage, computer failure or malfunction, or any and all
   other commercial damages or losses), even if such Contributor
   has been advised of the possibility of such damages.

9. Accepting Warranty or Additional Liability. While redistributing
   the Work or Derivative Works thereof, You may choose to offer,
   and charge a fee for, acceptance of support, warranty, indemnity,
   or other liability obligations and/or rights consistent with this
   License. However, in accepting such obligations, You may act only
   on Your own behalf and on Your sole responsibility, not on behalf
   of any other Contributor, and only if You agree to indemnify,
   defend, and hold each Contributor harmless for any liability
   incurred by, or claims asserted against, such Contributor by reason
   of your accepting any such warranty or additional liability.

END OF TERMS AND CONDITIONS

APPENDIX: How to apply the Apache License to your work.

   To apply the Apache License to your work, attach the following
   boilerplate notice, with the fields enclosed by brackets "[]"
   replaced with your own identifying information. (Don't include
   the brackets!)  The text should be enclosed in the appropriate
   comment syntax for the file format. We also recommend that a
   file or class name and description of purpose be included on the
   same "printed page" as the copyright notice for easier
   identification within third-party archives.

Copyright [yyyy] [name of copyright owner]

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

	http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
~~~~



Проверка островов и касаний краёв экрана, сравнение соседних слоёв, экспорт маски в PNG, зеркало детали и измерение расстояний реализованы в Liquid Slicer по мотивам инструментов UVtools. Анализ островов работает на строках растра движка Rust, зеркало меняет геометрию выбранной детали, а линейка использует шаг пикселя по обеим осям экрана. [Возможности UVtools](https://github.com/sn4k3/UVtools#features)

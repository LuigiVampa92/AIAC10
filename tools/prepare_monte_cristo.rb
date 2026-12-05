require 'json'
require 'digest'
require 'cgi'
root='data/corpora/monte_cristo'
raw=File.binread("#{root}/source.html")
s=raw.force_encoding('KOI8-R').encode('UTF-8')
s=s.sub(/.*?<\/form>/m,'').gsub(/<h2[^>]*>(.*?)<\/h2>/m){"\n\n## #{Regexp.last_match(1).gsub(/<[^>]*>/,'').strip}\n\n"}.gsub(/<[^>]*>/,'')
s=CGI.unescapeHTML(s).gsub("\r",'')
File.write("#{root}/full.txt",s)
heads=s.to_enum(:scan,/^## ([IVXLCDM1]+)\.? ([^\n]+)/).map{m=Regexp.last_match; [m.begin(0),m[1],m[2]]}
raise 'Chapter boundaries not found' if heads.length<8
chapters=heads.first(7).each_with_index.map do |(offset,num,title),i|
 text=s[offset...heads[i+1][0]]
 # Join printed line wraps inside a paragraph; preserve blank paragraphs and dialogue indentation.
 text=text.gsub(/([^\n])\n(?!\n|\s{2,}|##)/,'\\1 ')
 text=text.gsub(/\n(?=\s{2,}\S)/,"\n\n"); text=text.gsub(/[ \t]+/,' ').gsub(/^ +/,'').gsub(/\n{3,}/,"\n\n").strip+"\n"
 File.write("#{root}/chapter_#{format('%02d',i+1)}.txt",text)
 {chapter:num,title:title,characters:text.length,words:text.scan(/[[:alpha:][:digit:]]+(?:[-’'][[:alpha:][:digit:]]+)*/).length,paragraphs:text.split(/\n\s*\n/).length,sha256:Digest::SHA256.hexdigest(text)}
end
selected=(1..7).map{|i|File.read("#{root}/chapter_#{format('%02d',i)}.txt")}.join("\n")
File.write("#{root}/selected.txt",selected)
report={source:'https://www.lib.ru/INOOLD/DUMA/montekristo1.txt',downloaded:'2026-12-05',encoding:'KOI8-R',source_bytes:raw.bytesize,source_sha256:Digest::SHA256.hexdigest(raw),detected_chapters:heads.length,selected_chapters:chapters,selected_characters:selected.length,selected_words:chapters.sum{|c|c[:words]},page_equivalent_1800_characters:(selected.length/1800.0).round(1),selected_sha256:Digest::SHA256.hexdigest(selected),notes:'HTML removed; entities decoded; paragraph boundaries retained. Printed hyphenation and OCR errors retained to avoid changing quotations. Page equivalents are estimates, not printed page counts.'}
File.write('docs/results/week_05/day_01/corpus.json',JSON.pretty_generate(report)+"\n")
puts JSON.pretty_generate(report)

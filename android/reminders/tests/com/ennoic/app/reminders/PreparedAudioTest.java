package com.ennoic.app.reminders;
import org.junit.Test;import static org.junit.Assert.*;
public class PreparedAudioTest {
 @Test public void accountBoundCallAudioCannotBeReusedByAnotherCallOrAfterExpiry(){byte[] a=new byte[100];PreparedAudio.put("a",a,100);assertNull(PreparedAudio.take("b",1));PreparedAudio.put("a",a,100);assertSame(a,PreparedAudio.take("a",99));assertNull(PreparedAudio.take("a",99));PreparedAudio.put("a",a,100);assertNull(PreparedAudio.take("a",100));}
 @Test public void oversizedAudioIsDropped(){PreparedAudio.put("a",new byte[800001],100);assertNull(PreparedAudio.take("a",1));}
}
